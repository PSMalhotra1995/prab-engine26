
import os, re
from openai import OpenAI

# ----------------- Helpers & Rules -----------------

def _read_rules() -> str:
    try:
        with open("prab/config/rules_aug2025.md", "r", encoding="utf-8") as f:
            return f.read()
    except Exception:
        return ""

RULES_TEXT = _read_rules()

SYSTEM_PROMPT = f"""
You are PR.A.B — a registrar-grade neurosurgical triage assistant for CUH.
Follow the August 2025 locked rules EXACTLY. Use the structure:

- Age
- Presenting complaint + duration
- PMH
- MH (neurosurgically relevant only)
- SH (functional baseline)
- O/e
- Imaging summary (≤2 lines: key finding + key negatives)

Then EITHER:
- **Missing Information Required** (no triage/plan until resolved), OR
- **Triage Status – <icon>** and **Plan** (when information is complete).

Keep concise, neutral (no protocol names or operative directives).
Rules (for reference): {RULES_TEXT}
"""

INFECTION_KW = ["abscess","empyema","infection","infective","discitis","osteomyelitis","wound infection","purulent","fever","pyrexia","collection","ring-enhancing","enhancing lesion","sepsis"]
SEVERE_CUES = ["midline shift","mass effect","herniation","hydrocephalus","decline in gcs","uncal","tonsillar","compressed basal cisterns"]
OPERATIVE_TERMS = ["evacuation","decompression","craniectomy","craniotomy","burr hole","drainage","clip","coil","theatre","operative","surgery"]
BENIGN_CUES = ["small","shallow","trace","minimal","no midline shift","no mass effect","no hydrocephalus","no significant mass effect"]

def _client(api_key: str) -> OpenAI:
    return OpenAI(api_key=api_key)

def _text(t: str) -> str:
    return (t or "").lower()

def _has_full_radiology_report(t: str) -> bool:
    tl = _text(t)
    if "imaging report" in tl or "report:" in tl:
        return True
    terms = ["midline shift","mass effect","ventricle","cistern","extra-axial","intra-axial","sulcal","oedema","edema","contrast","enhancement","fracture","restricted diffusion","dwi","adc"]
    return sum(k in tl for k in terms) >= 3 and len(tl) > 250

def _focal_neuro_documented(t: str) -> bool:
    tl = _text(t)
    if any(k in tl for k in ["no focal deficit","no focal neurology","nad","pns - nad","cerebellar exam - nad"]):
        return True
    if any(k in tl for k in ["hemiparesis","hemiplegia","aphasia","dysphasia","cranial nerve palsy","new weakness","new numbness"]):
        return True
    return False

def _infection_suspected(t: str) -> bool:
    tl = _text(t)
    return any(k in tl for k in INFECTION_KW)

def _is_small_benign_sdh(t: str) -> bool:
    tl = _text(t)
    size_ok = any(s in tl for s in [" 5 mm", " 5mm", " up to 5 mm", " up to 5mm", " 6 mm", " 6mm", " ≤5", "<=5", " ≤6", "<=6"])
    benign = any(k in tl for k in ["no midline shift", "no mass effect", "no significant mass effect"])
    gcs_ok = ("gcs 15" in tl) or ("gcs 15/15" in tl) or ("gcs e4 v5 m6" in tl)
    mentions_sdh = ("sdh" in tl) or ("subdural" in tl)
    return mentions_sdh and size_ok and benign and gcs_ok

def _operative_considered(t: str) -> bool:
    tl = _text(t)
    # Hard guard: conservative SDH scenario
    if _is_small_benign_sdh(t):
        return False
    # Explicit op or severe cues
    if any(k in tl for k in OPERATIVE_TERMS):
        return True
    if any(k in tl for k in SEVERE_CUES):
        return True
    # Benign descriptors downweight
    if any(k in tl for k in BENIGN_CUES):
        return False
    return False

def build_missing_list(ref_text: str) -> list[str]:
    t = ref_text or ""
    missing = []

    # Essentials only if absent
    if not _focal_neuro_documented(t):
        missing.append("Presence/absence of focal neurological deficits.")
    if not _has_full_radiology_report(t):
        missing.append("Complete radiology report (not just a summary).")

    # Conservative SDH guard → no bundles
    if _is_small_benign_sdh(t):
        seen = set(); dedup = []
        for x in missing:
            if x not in seen:
                dedup.append(x); seen.add(x)
        return dedup

    # Context bundles
    if _infection_suspected(t):
        missing.extend([
            "CRP, WCC, temperature.",
            "Recent infections and blood cultures (if relevant)."
        ])
    if _operative_considered(t):
        missing.extend([
            "FBC (Hb, WCC, platelets).",
            "Coagulation (PT, APTT, INR).",
            "U&E (Na, K+, Creatinine/eGFR).",
            "Group & Save / Crossmatch.",
        ])

    # Deduplicate preserving order
    seen = set(); dedup = []
    for x in missing:
        if x not in seen:
            dedup.append(x); seen.add(x)
    return dedup

def _neutralise(text: str) -> str:
    reps = [
        (r"(?im)^\\s*Admit under.*$", "Requires urgent transfer to CUH for assessment +/- management"),
        (r"(?im)^\\s*Proceed to .*operat.*$", "Neurosurgical assessment +/- intervention as indicated"),
        (r"(?im)as per .*protocol", ""),
        (r"(?im)per CUH .*protocol", ""),
        (r"(?im)\\(.*protocol.*\\)", ""),
        (r"(?im)Initiate empiric .*antibiotics.*$", "Initiate empirical CNS-cover IV antibiotics after cultures"),
        (r"(?im)Start empiric .*antibiotics.*$", "Initiate empirical CNS-cover IV antibiotics after cultures"),
    ]
    out = text
    for pat, rep in reps:
        out = re.sub(pat, rep, out)
    out = out.replace("\\\\n", "\\n")
    out = re.sub(r"\\n{3,}", "\\n\\n", out)
    return out

def _format_sections(text: str) -> str:
    # Clean imaging header if LLM echoes hints; enforce blank line after it
    text = re.sub(r"(?i)imaging summary\\s*\\(.*?\\)", "Imaging summary", text)
    text = re.sub(r"(?m)^(Imaging summary.*)$", r"\\1\\n", text)
    text = re.sub(r"\\n{3,}", "\\n\\n", text)
    return text

# ----------------- Phases -----------------

def initial_phase_llm(api_key: str, referral_text: str) -> str:
    client = _client(api_key)
    resp = client.responses.create(
        model="gpt-5",
        input=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Referral text:\\n{referral_text}\\n\\nTask: Produce the SUMMARY only (no triage/plan). Keep the imaging summary ≤2 lines (key finding + key negatives). Keep concise."}
        ],
    )
    summary = _neutralise(resp.output_text)
    # Strip any leakage
    summary = re.sub(r"(?is)\\*\\*?\\s*plan.*", "", summary)
    summary = re.sub(r"(?is)triage.*", "", summary)
    # Format
    summary = _format_sections(summary)

    gaps = build_missing_list(referral_text)
    if gaps:
        miss = "**Missing Information Required:**\\n" + "\\n".join(f"- {x}" for x in gaps)
        return summary.strip() + "\\n\\n" + miss + "\\n"
    else:
        return summary.strip() + "\\n\\n_Core information present. Ready to generate triage and plan._\\n"

def final_phase_llm(api_key: str, referral_text: str, referrer_update: str) -> str:
    combined = (referral_text or "") + "\\n" + (referrer_update or "")
    gaps = build_missing_list(combined)
    if gaps:
        return initial_phase_llm(api_key, combined)

    client = _client(api_key)
    resp = client.responses.create(
        model="gpt-5",
        input=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Referral text (complete):\\n{combined}\\n\\nTask: Produce SUMMARY + 'Triage Status – <icon>' + concise PLAN (neutral template phrasing). Keep imaging ≤2 lines and insert a blank line before the triage line."}
        ],
    )
    out = _neutralise(resp.output_text)
    out = _format_sections(out)

    # Normalize triage line
    lines = out.splitlines()
    triage_icon = None
    new_lines = []
    for ln in lines:
        lnl = ln.lower()
        if "triage" in lnl and any(ic in ln for ic in ["🔴","🟠","🟢"]):
            triage_icon = "🔴" if "🔴" in ln else "🟠" if "🟠" in ln else "🟢"
            continue
        new_lines.append(ln)
    if triage_icon:
        new_lines.append("")
        new_lines.append(f"Triage Status – {triage_icon}")
    out = "\\n".join(new_lines)
    out = out.replace("\\\\n", "\\n")
    return out
