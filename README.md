
# PRAB Engine v26 — CUH Neurosurgery (Locked Rules)

**Locked behaviour (v26):**
- Two-step flow:
  1) **Summary + Missing Information Required** (only if it changes management). **No triage, no plan** here.
  2) When complete → **Summary + Triage Status – 🔴/🟠/🟢 + Plan** (concise, neutral).
- Ask only for information that changes management:
  - Infection bundle only if infection/abscess/discitis/wound infection suspected.
  - Pre-op bundle (FBC, Coag, U&E, G&S) only if operative management considered.
  - DOAC last dose/time only if operative path considered.
- **Hard guard:** Small benign traumatic SDH (≤6 mm, no MLS/mass effect, GCS 15) → conservative pathway; no lab bundles.
- Anonymous workflow (no name/gender prompts).
- Concise registrar-style **Imaging summary** (≤2 lines; key finding + key negatives).
- Always a blank line after Imaging summary.
- Triage line appears only with plan; exact format: `Triage Status – <icon>`.

## Run
```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```
