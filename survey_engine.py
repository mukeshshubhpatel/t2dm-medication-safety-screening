"""Dynamic ADE (adverse drug event) screening-survey generator.

Two sources feed each module, merged and deduplicated by canonical ADE
concept:

1. A curated drug-class rule table (ade_utils.ADVERSE_EFFECT_RULES) —
   deterministic, literature-based, always available as a safety net.
2. Per-DRUG (not just per-class) major symptoms pulled from real SIDER
   postmarketing data and curated by an LLM (symptom_curation.py) into
   plain language — cached to disk per unique drug name, so this is a
   one-time cost per drug, not a per-patient or per-render LLM call. If
   the LLM/cache is unavailable, source 1 alone still produces a full
   survey.

Design rules:
1. Modules are deduplicated across medications by canonical ADE concept
   (e.g. two drugs that both risk hypoglycemia produce ONE module) and
   record which of the patient's medications triggered them.
2. Questions never name a drug or ask the patient to judge causation —
   only observable symptoms / clinician-confirmed findings.
3. Follow-up (severity) questions only appear under a module once its
   parent question is answered "Yes"; other modules are never skipped.
4. Every question is worded in plain, ~6th-8th grade language.
"""
from __future__ import annotations

import logging
import re

from ade_utils import ADVERSE_EFFECT_RULES, normalize_compact

log = logging.getLogger(__name__)

# ── Rule items that are cautions/behaviors, not observable symptoms ───────────
# These are dropped rather than turned into a (confusing) survey question.
_SKIP_SUBSTRINGS = ("dosing error",)

# ── Generic follow-up questions shown under any "serious" module answered Yes ──
GENERIC_SERIOUS_FOLLOWUPS = [
    {"id": "severity", "text": "How bad was it?", "type": "choice",
     "options": ["Not too bad", "Bad", "Very bad"]},
    {"id": "care_sought", "text": "Did you need to see a doctor, go to urgent care, "
                                   "or go to the emergency room because of this?",
     "type": "yes_no"},
    {"id": "ongoing", "text": "Are you still having this problem now?", "type": "yes_no"},
]

# ── Canonical ADE catalog ───────────────────────────────────────────────────────
# key -> { match: [substrings that identify a rule item as this ADE],
#          tier: "serious" | "routine",
#          text: plain-language yes/no/unsure question,
#          extra_followups: optional module-specific follow-up questions,
#          type: question type for the parent question }
CANONICAL_ADE: dict[str, dict] = {
    # ── Serious / needs-attention tier ─────────────────────────────────────────
    "hypoglycemia": {
        "match": ["hypoglycemia", "hypoglycaemia"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you recently experienced shakiness, sweating, or feeling lightheaded?",
        "extra_followups": [
            {"id": "glucose_reading", "text": "If you checked it, what was your blood sugar "
                                               "reading at the time? (leave blank if you don't know)",
             "type": "numeric"},
        ],
    },
    "lactic_acidosis": {
        "match": ["lactic acidosis"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had sudden, severe tiredness along with muscle pain, trouble "
                "breathing, or an upset stomach that came on quickly?",
    },
    "vitamin_b12_deficiency": {
        "match": ["vitamin b12"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Has a doctor or blood test told you that your vitamin B12 level is low, "
                "or have you felt numbness/tingling in your hands or feet?",
    },
    "hypokalemia": {
        "match": ["hypokalemia", "hypokalaemia"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Has a doctor or blood test told you that your potassium level is low, or "
                "have you had muscle cramps or weakness along with an irregular heartbeat?",
    },
    "hyperkalemia": {
        "match": ["hyperkalemia", "hyperkalaemia", "high potassium"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Has a doctor or blood test told you that your potassium level is high?",
    },
    "pancreatitis": {
        "match": ["pancreatitis"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had bad stomach pain that spreads to your back, along with "
                "nausea or vomiting, that lasted more than a day?",
    },
    "gallbladder_disease": {
        "match": ["gallbladder"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had sudden pain in the upper right side of your belly, "
                "especially after eating?",
    },
    "dehydration": {
        "match": ["dehydration", "volume depletion"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you felt very thirsty, dizzy when standing up, or noticed you're "
                "urinating much less than usual?",
    },
    "euglycemic_ketoacidosis": {
        "match": ["ketoacidosis"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had nausea, vomiting, belly pain, or unusually fast, deep "
                "breathing, even if your blood sugar reading looked normal?",
    },
    "urinary_tract_infection": {
        "match": ["urinary tract infection"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had pain or burning when you urinate, or needed to urinate "
                "much more often than usual, possibly with a fever?",
    },
    "worsening_heart_failure": {
        "match": ["heart failure"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had new or worse swelling in your legs or belly, shortness of "
                "breath, or sudden weight gain over a few days?",
    },
    "liver_injury": {
        "match": ["liver"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Has a doctor or blood test told you something is wrong with your liver, "
                "or have you had yellowing of your skin or eyes, dark urine, or ongoing "
                "belly pain?",
    },
    "myopathy": {
        "match": ["myopathy"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had new muscle pain, soreness, or weakness in your arms or "
                "legs that you haven't had before?",
    },
    "rhabdomyolysis": {
        "match": ["rhabdomyolysis"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had severe muscle pain or weakness along with dark or "
                "tea-colored urine?",
    },
    "overdose_heart_symptoms": {
        "match": ["chest pain or rapid heart rate"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had chest pain or felt your heart racing or pounding?",
    },
    "bone_loss": {
        "match": ["bone loss"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Has a doctor told you that you have weak bones (osteoporosis) or "
                "have you broken a bone without a serious injury?",
    },
    "angioedema": {
        "match": ["angioedema"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had sudden swelling of your face, lips, tongue, or throat, or "
                "trouble swallowing or breathing?",
    },
    "kidney_function_changes": {
        "match": ["kidney function", "kidney injury", "renal failure", "renal impairment"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Has a doctor or blood test told you there has been a change in how well "
                "your kidneys are working?",
    },
    "slow_heart_rate": {
        "match": ["slow heart rate"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you felt your heartbeat was unusually slow, or felt lightheaded or "
                "faint along with it?",
    },
    "gi_bleeding": {
        "match": ["stomach bleeding", "unusual bleeding", "haemorrhage", "hemorrhage", "haematuria", "hematuria"],
        "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had black or bloody stools, blood in your urine, or bleeding or large bruises "
                "that are hard to explain?",
    },
    "mood_changes": {
        "match": ["thoughts of harming", "mood changes", "mood or behavior"],
        "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had serious changes in your mood, or thoughts of harming yourself?",
    },
    "electrolyte_imbalance": {
        "match": ["low sodium", "low magnesium", "hyponatr", "hypomagnes"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Has a doctor or blood test told you that your sodium, potassium, or magnesium level is "
                "low, or have you had new confusion, muscle cramps, or severe weakness?",
    },
    "gout": {
        "match": ["gout"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had sudden, severe joint pain and swelling that often starts in "
                "the big toe?",
    },
    "severe_sedation": {
        "match": ["severe drowsiness", "respiratory depression"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you felt so drowsy that it affected your breathing, or had trouble waking up?",
    },

    "falls_unsteadiness": {
        "match": ["falls", "unsteadiness", "balance disorder"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you fallen, almost fallen, or felt unsteady when walking?",
        "extra_followups": [{"id": "injury", "type": "yes_no", "text": "Were you hurt when you fell?"}],
    },
    "confusion_memory": {
        "match": ["confusion", "memory", "confusional", "amnesia", "cognitive"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you or your family noticed new confusion, memory problems, or trouble finding words?",
    },
    "parkinsonism": {
        "match": ["parkinson", "stiffness", "slow movement", "extrapyramidal", "akathisia"], "tier": "serious",
        "type": "yes_no_unsure",
        "text": "Have you noticed new shaking, stiffness, slower movements, or a shuffling walk?",
    },
    "hyperglycemia": {
        "match": ["high blood sugar", "hyperglyc"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have your blood sugar readings been much higher than usual, or have you been very "
                "thirsty and urinating a lot?",
        "extra_followups": [{"id": "glucose_reading", "type": "numeric",
            "text": "What was your highest reading? (leave blank if you don't know)"}],
    },
    "serotonin_syndrome": {
        "match": ["serotonin"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had fever, heavy sweating, muscle twitching or jerking, and felt agitated, "
                "all at the same time?",
    },
    "tendon_injury": {
        "match": ["tendon"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had sudden pain, swelling, or a snapping feeling at the back of your ankle "
                "or in another joint?",
    },
    "breathing_problems": {
        "match": ["shortness of breath", "lung damage", "dyspnoea", "dyspnea", "pneumonitis",
                  "interstitial lung"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had new shortness of breath, or a cough that keeps getting worse?",
    },
    "nerve_damage": {
        "match": ["numbness", "tingling", "neuropathy", "nerve damage"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you had numbness, tingling, or burning in your hands or feet?",
    },
    "vision_changes": {
        "match": ["vision", "visual", "xanthopsia"], "tier": "serious", "type": "yes_no_unsure",
        "text": "Have you noticed changes in your vision, such as blurry vision or seeing yellow or "
                "green colors or halos?",
    },

    # ── Routine / everyday tier ──────────────────────────────────────────────────
    # Each routine module carries one tailored follow-up (shown only if the
    # parent question is answered "Yes") so the clinical portal gets more
    # than a bare yes/no — timing, pattern, or impact that helps triage.
    "nausea_vomiting": {
        "match": ["nausea", "vomiting"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you felt sick to your stomach or thrown up?",
        "extra_followups": [{"id": "timing", "type": "yes_no",
            "text": "Does it happen around the time you take your medicine?"}],
    },
    "diarrhea": {
        "match": ["diarrhea", "diarrhoea"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you had loose or watery stools more often than usual?",
        "extra_followups": [{"id": "duration", "type": "choice",
            "text": "How many days has this been happening?",
            "options": ["1-2 days", "3-7 days", "More than a week"]}],
    },
    "constipation": {
        "match": ["constipation"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you had trouble having a bowel movement, or gone less often than usual?",
        "extra_followups": [{"id": "duration", "type": "choice",
            "text": "How many days has this been happening?",
            "options": ["1-2 days", "3-7 days", "More than a week"]}],
    },
    "stomach_discomfort": {
        "match": ["abdominal discomfort", "gi upset", "bloating", "flatulence", "stomach upset"],
        "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you had an upset stomach, bloating, or extra gas?",
        "extra_followups": [{"id": "timing", "type": "yes_no",
            "text": "Does it happen mostly after eating?"}],
    },
    "decreased_appetite": {
        "match": ["decreased appetite"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you felt hungry much less than usual?",
        "extra_followups": [{"id": "weight_loss", "type": "yes_no",
            "text": "Have you lost weight because of this?"}],
    },
    "weight_gain": {
        "match": ["weight gain"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you gained weight without trying to?",
        "extra_followups": [{"id": "pace", "type": "choice",
            "text": "Did this happen over a few weeks or more gradually over months?",
            "options": ["A few weeks", "A few months", "Longer"]}],
    },
    "weight_loss": {
        "match": ["weight loss"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you lost weight without trying to?",
        "extra_followups": [{"id": "on_purpose", "type": "yes_no",
            "text": "Was this on purpose, from dieting or exercise?"}],
    },
    "injection_site_irritation": {
        "match": ["injection-site"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you had redness, itching, or a lump where you give yourself an injection?",
        "extra_followups": [{"id": "same_spot", "type": "yes_no",
            "text": "Does it happen at the same spot each time?"}],
    },
    "headache": {
        "match": ["headache"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you had headaches more often than usual?",
        "extra_followups": [{"id": "frequency", "type": "choice",
            "text": "How often does this happen?",
            "options": ["Rarely", "A few times a week", "Almost every day"]}],
    },
    "dizziness": {
        "match": ["dizziness"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you felt dizzy or unsteady on your feet?",
        "extra_followups": [{"id": "standing", "type": "yes_no",
            "text": "Does it happen when you stand up quickly?"}],
    },
    "fatigue": {
        "match": ["fatigue"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you felt unusually tired or worn out?",
        "extra_followups": [{"id": "impact", "type": "yes_no",
            "text": "Is it getting in the way of your daily activities?"}],
    },
    "dry_cough": {
        "match": ["dry cough", "cough"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you had a dry cough that won't go away?",
        "extra_followups": [{"id": "lying_down", "type": "yes_no",
            "text": "Does it get worse when you're lying down?"}],
    },
    "swelling": {
        "match": ["edema", "ankle swelling", "swelling in"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you noticed swelling in your legs, ankles, or feet?",
        "extra_followups": [{"id": "location", "type": "choice",
            "text": "Is it in one leg or both?",
            "options": ["One leg", "Both legs"]}],
    },
    "flushing": {
        "match": ["flushing"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you had sudden warmth or redness in your face or neck?",
        "extra_followups": [{"id": "trigger", "type": "yes_no",
            "text": "Does it happen after eating or drinking alcohol?"}],
    },
    "muscle_joint_pain": {
        "match": ["muscle aches", "joint pain", "musculoskeletal"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you had muscle aches or joint pain?",
        "extra_followups": [{"id": "location", "type": "choice",
            "text": "Is the pain in one area or spread over several places?",
            "options": ["One area", "Several areas"]}],
    },
    "palpitations": {
        "match": ["palpitations"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you noticed your heart pounding, fluttering, or racing?",
        "extra_followups": [{"id": "when", "type": "choice",
            "text": "Does it happen at rest, during activity, or both?",
            "options": ["At rest", "During activity", "Both"]}],
    },
    "insomnia": {
        "match": ["insomnia", "trouble sleeping"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you had trouble falling or staying asleep?",
        "extra_followups": [{"id": "pattern", "type": "choice",
            "text": "Is it mostly trouble falling asleep, or waking up during the night?",
            "options": ["Falling asleep", "Waking up at night", "Both"]}],
    },
    "tremors": {
        "match": ["tremor"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you noticed shaking in your hands that you can't control?",
        "extra_followups": [{"id": "hunger", "type": "yes_no",
            "text": "Does it happen more when you're hungry or haven't eaten?"}],
    },
    "increased_urination": {
        "match": ["increased urination"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you been urinating more often than usual?",
        "extra_followups": [{"id": "night", "type": "yes_no",
            "text": "Is it worse at night?"}],
    },
    "genital_yeast_infection": {
        "match": ["genital yeast"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you had itching or irritation in your genital area?",
        "extra_followups": [{"id": "first_time", "type": "yes_no",
            "text": "Is this the first time this has happened?"}],
    },
    "thirst": {
        "match": ["thirst"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you felt unusually thirsty?",
        "extra_followups": [{"id": "urination", "type": "yes_no",
            "text": "Are you also urinating more than usual?"}],
    },
    "upper_respiratory_symptoms": {
        "match": ["upper respiratory"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you had cold-like symptoms, such as a runny nose or sore throat?",
        "extra_followups": [{"id": "fever", "type": "yes_no",
            "text": "Have you had a fever along with this?"}],
    },
    "fracture": {
        "match": ["fracture"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you broken a bone recently?",
        "extra_followups": [{"id": "fall", "type": "yes_no",
            "text": "Did this happen from a fall or injury?"}],
    },
    "bruising": {
        "match": ["bruising"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you noticed you bruise more easily than before?",
        "extra_followups": [{"id": "location", "type": "yes_no",
            "text": "Are the bruises showing up without you bumping into anything?"}],
    },
    "anxiety": {
        "match": ["nervous", "restless", "anxiety"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you felt more nervous, restless, or on edge than usual?",
        "extra_followups": [{"id": "impact", "type": "yes_no",
            "text": "Is it getting in the way of your daily activities?"}],
    },
    "drowsiness": {
        "match": ["drowsiness"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you felt unusually sleepy or drowsy during the day?",
        "extra_followups": [{"id": "driving", "type": "yes_no",
            "text": "Has it made it unsafe for you to drive or use machines?"}],
    },
    "muscle_cramps": {
        "match": ["muscle cramps"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Have you had muscle cramps?",
        "extra_followups": [{"id": "when", "type": "choice",
            "text": "Do they happen mostly at night or during the day?",
            "options": ["Mostly at night", "Mostly during the day", "Both"]}],
    },
    "dry_mouth": {
        "match": ["dry mouth"], "tier": "routine", "type": "yes_no_unsure",
        "text": "Has your mouth felt unusually dry?",
        "extra_followups": [{"id": "impact", "type": "yes_no",
            "text": "Does it make it hard to talk, chew, or swallow?"}],
    },
    "urinary_urgency": {
        "match": ["urinary urgency", "incontinence", "micturition urgency"], "tier": "routine",
        "type": "yes_no_unsure",
        "text": "Have you had sudden strong urges to urinate, or leaked urine before reaching the bathroom?",
        "extra_followups": [{"id": "new", "type": "yes_no", "text": "Is this new in the last few months?"}],
    },
}

_KEY_ORDER = list(CANONICAL_ADE.keys())

# Rough clinical-urgency ranking used only to pick which "serious" modules
# to lead with when the survey is shortened to a couple of questions. Not a
# validated triage tool — just a sensible ordering among our own canonical
# categories. Anything not listed (including ad-hoc LLM-sourced modules)
# defaults to the lowest tier.
_URGENCY_RANK: dict[str, int] = {
    key: rank for rank, keys in enumerate([
        # rank 0 (highest urgency)
        ["lactic_acidosis", "angioedema", "hyperkalemia", "euglycemic_ketoacidosis",
         "rhabdomyolysis", "gi_bleeding", "mood_changes", "severe_sedation",
         "worsening_heart_failure", "hypoglycemia", "overdose_heart_symptoms",
         "slow_heart_rate", "serotonin_syndrome", "breathing_problems", "tendon_injury"],
        # rank 1
        ["pancreatitis", "gallbladder_disease", "dehydration", "urinary_tract_infection",
         "liver_injury", "myopathy", "vitamin_b12_deficiency", "hypokalemia",
         "kidney_function_changes", "bone_loss", "electrolyte_imbalance", "gout",
         "falls_unsteadiness", "confusion_memory", "parkinsonism", "hyperglycemia",
         "nerve_damage", "vision_changes"],
    ], start=0)
    for key in keys
}


# ── Patient complaint -> catalog concepts ─────────────────────────────────────
# Plain-language symptom vocabulary used to match what the patient says is
# bothering them to the catalog. General symptom wording, not case-specific.
COMPLAINT_TERMS: dict[str, list[str]] = {
    "hypoglycemia": ["sweat", "shaky", "shakiness", "low sugar", "low blood sugar", "hypoglyc", "confus", "faint"],
    "lactic_acidosis": ["lactic"],
    "vitamin_b12_deficiency": ["numb", "tingl", "pins and needles", "b12"],
    "hypokalemia": ["cramp", "low potassium"],
    "hyperkalemia": ["high potassium", "weakness"],
    "pancreatitis": ["stomach pain", "belly pain", "abdominal pain"],
    "gallbladder_disease": ["upper right", "right side pain"],
    "dehydration": ["thirst", "dizzy when standing", "low urine", "less urine", "urinating less", "dehydrat"],
    "euglycemic_ketoacidosis": ["vomit", "fast breathing", "ketone"],
    "urinary_tract_infection": ["burning when", "painful urination", "uti"],
    "worsening_heart_failure": ["short of breath", "shortness of breath", "breathless", "leg swelling", "weight gain"],
    "liver_injury": ["yellow skin", "yellow eyes", "jaundice", "dark urine"],
    "myopathy": ["muscle pain", "muscle weak", "muscle ache", "sore muscle", "weakness"],
    "rhabdomyolysis": ["dark urine", "tea colored", "tea-colored", "muscle pain"],
    "overdose_heart_symptoms": ["chest pain", "racing heart", "pounding", "palpitat"],
    "bone_loss": ["fracture", "broke"],
    "angioedema": ["swollen lips", "lip swelling", "face swelling", "tongue swelling", "throat swelling"],
    "kidney_function_changes": ["low urine", "less urine", "urinating less", "kidney", "creatinine"],
    "slow_heart_rate": ["slow pulse", "slow heart", "low heart rate", "faint"],
    "gi_bleeding": ["blood", "bleed", "bruis", "black stool"],
    "mood_changes": ["agitat", "mood", "depress", "suicid"],
    "electrolyte_imbalance": ["confus", "cramp", "low sodium", "low magnesium", "severe weakness"],
    "gout": ["gout", "toe pain"],
    "severe_sedation": ["hard to wake", "hard to arouse", "slow breathing", "shallow breathing", "unresponsive",
                        "very drowsy"],
    "falls_unsteadiness": ["fall", "fell", "unsteady", "balance"],
    "confusion_memory": ["confus", "memory", "forget", "word-finding", "finding words", "disorient"],
    "parkinsonism": ["tremor", "shak", "stiff", "slow movement", "slower movement", "shuffl", "restless"],
    "hyperglycemia": ["high sugar", "high blood sugar", "high glucose", "glucose reading", "sugar reading",
                      "hyperglyc", "glucose 3", "glucose in the 3"],
    "serotonin_syndrome": ["twitch", "jerk", "sweat", "fever", "agitat"],
    "tendon_injury": ["tendon", "achilles", "behind the ankle", "behind ankle", "heel pain", "snap"],
    "breathing_problems": ["short of breath", "shortness of breath", "breathless", "breathing", "cough"],
    "nerve_damage": ["numb", "tingl", "burning feet", "pins and needles"],
    "vision_changes": ["vision", "yellow", "halo", "blurr"],
    "nausea_vomiting": ["nause", "vomit", "sick to"],
    "diarrhea": ["diarr", "loose stool", "watery stool"],
    "constipation": ["constipat"],
    "stomach_discomfort": ["stomach", "bloat", "gas", "indigestion"],
    "decreased_appetite": ["appetite"],
    "weight_gain": ["weight gain", "gained weight"],
    "weight_loss": ["weight loss", "lost weight"],
    "injection_site_irritation": ["injection"],
    "headache": ["headache"],
    "dizziness": ["dizz", "lightheaded", "unsteady", "vertigo"],
    "fatigue": ["fatigue", "tired", "malaise", "exhaust"],
    "dry_cough": ["cough", "throat tickle"],
    "swelling": ["swell", "edema", "puffy"],
    "flushing": ["flush"],
    "muscle_joint_pain": ["muscle pain", "joint pain", "aches", "back pain", "knee pain", "ankle pain"],
    "palpitations": ["palpitat", "racing", "pounding", "flutter"],
    "insomnia": ["insomnia", "sleep"],
    "tremors": ["tremor", "shak"],
    "increased_urination": ["frequent urination", "urinating more", "peeing more"],
    "urinary_urgency": ["urgency", "incontinen", "leak", "accident"],
    "genital_yeast_infection": ["genital itch"],
    "thirst": ["thirst"],
    "upper_respiratory_symptoms": ["runny nose", "sore throat"],
    "fracture": ["fracture", "broke"],
    "bruising": ["bruis"],
    "anxiety": ["anxi", "nervous", "restless", "agitat", "on edge"],
    "drowsiness": ["drows", "sleepy", "sedat"],
    "muscle_cramps": ["cramp"],
    "dry_mouth": ["dry mouth"],
}

_NEGATIONS = ("no ", "not ", "denies ", "without ", "never ")


def match_complaint(complaint: str) -> set[str]:
    """Catalog keys whose symptom vocabulary appears in the patient's own words."""
    text = " " + str(complaint or "").lower() + " "
    hits: set[str] = set()
    for key, terms in COMPLAINT_TERMS.items():
        for t in terms:
            i = text.find(t)
            if i < 0:
                continue
            before = text[max(0, i - 12):i]
            if any(n in before for n in _NEGATIONS):
                continue
            hits.add(key)
            break
    return hits


# ── Patient-relevance rules (C_s) from conditions and age ─────────────────────
CONDITION_RELEVANCE: dict[str, list[str]] = {
    "kidney": ["hypoglycemia", "hyperkalemia", "kidney_function_changes", "lactic_acidosis",
               "electrolyte_imbalance", "severe_sedation"],
    "ckd": ["hypoglycemia", "hyperkalemia", "kidney_function_changes", "lactic_acidosis",
            "electrolyte_imbalance", "severe_sedation"],
    "heart failure": ["swelling", "dehydration", "worsening_heart_failure", "hyperkalemia"],
    "dementia": ["confusion_memory", "falls_unsteadiness", "drowsiness"],
    "neurocognitive": ["confusion_memory", "falls_unsteadiness", "drowsiness"],
    "copd": ["breathing_problems", "severe_sedation"],
    "osteoporosis": ["falls_unsteadiness", "bone_loss", "fracture"],
}
OLDER_ADULT_RELEVANT = ["falls_unsteadiness", "confusion_memory", "drowsiness", "dizziness",
                        "severe_sedation", "hypoglycemia", "electrolyte_imbalance"]

# Equation 1 weights (alpha, beta, theta, delta). Fixed a priori:
# severity and patient relevance weighted highest, frequency lowest.
EQ1_WEIGHTS = (0.25, 0.35, 0.10, 0.30)


def _severity_score(m: dict) -> float:
    if m["tier"] == "serious":
        return 1.0 if _URGENCY_RANK.get(m["key"]) == 0 else 0.75
    return 0.4


def score_modules(modules: list[dict], complaint: str = "", conditions=(), age=None,
                  weights=EQ1_WEIGHTS) -> list[dict]:
    """Attach A_s, V_s, F_s, C_s and P_s (Equation 1) to each module."""
    a, b, th, d = weights
    complaint_keys = match_complaint(complaint)
    cond_text = " ".join(str(c).lower() for c in (conditions or []))
    cond_keys: set[str] = set()
    for word, keys in CONDITION_RELEVANCE.items():
        if word in cond_text:
            cond_keys.update(keys)
    try:
        if age is not None and float(age) >= 75:
            cond_keys.update(OLDER_ADULT_RELEVANT)
    except (TypeError, ValueError):
        pass
    max_trig = max((len(m["triggering_medications"]) for m in modules), default=1) or 1
    for m in modules:
        A = len(m["triggering_medications"]) / max_trig
        V = _severity_score(m)
        F = float(m.get("freq_score", 0.5))
        complaint_hit = m["key"] in complaint_keys
        C = min(1.0, (1.0 if complaint_hit else 0.0) + (0.5 if m["key"] in cond_keys else 0.0))
        m["scores"] = {"A": round(A, 3), "V": V, "F": round(F, 3), "C": C}
        m["priority"] = round(a * A + b * V + th * F + d * C, 4)
        m["complaint_match"] = complaint_hit
        m["red_flag"] = m["tier"] == "serious" and _URGENCY_RANK.get(m["key"]) == 0
    return modules


def rank_modules(modules: list[dict], complaint: str = "", conditions=(), age=None,
                 weights=EQ1_WEIGHTS) -> list[dict]:
    """Algorithm 1 ordering: modules matching the patient's complaint first,
    then red-flag modules, then everything else; each group by P_s."""
    score_modules(modules, complaint, conditions, age, weights)
    def key(m):
        group = 0 if m["complaint_match"] else (1 if m["red_flag"] else 2)
        return (group, -m["priority"], m["key"])
    return sorted(modules, key=key)


def select_survey(modules: list[dict], complaint: str = "", conditions=(), age=None, k: int = 6) -> list[dict]:
    """Top-K questionnaire: complaint-related items, then red flags, then by priority."""
    return rank_modules(modules, complaint, conditions, age)[:k]


# ── Algorithm 1, exactly as described in the paper ───────────────────────────
# Ps = alpha*A + beta*V + theta*F + delta*C, all components in [0, 1],
# weights non-negative and summing to 1. Red-flag symptoms bypass the
# weighted ranking, go first, and are ALL retained even beyond K.
# "Preliminary weights emphasize severity and medication relevance."
PAPER_WEIGHTS = (0.35, 0.35, 0.15, 0.15)   # alpha (A), beta (V), theta (F), delta (C)


def _condition_hits(key: str, conditions=(), age=None, meal_irregular: bool = False) -> int:
    cond_text = " ".join(str(c).lower() for c in (conditions or []))
    hits = sum(1 for word, keys in CONDITION_RELEVANCE.items() if word in cond_text and key in keys)
    try:
        if age is not None and float(age) >= 75 and key in OLDER_ADULT_RELEVANT:
            hits += 1
    except (TypeError, ValueError):
        pass
    if meal_irregular and key == "hypoglycemia":
        hits += 1
    return hits


def algorithm1(modules: list[dict], conditions=(), age=None, prior_reports=(), k: int = 6,
               weights=PAPER_WEIGHTS, red_flag_bypass: bool = True, retain_all_red_flags: bool = True,
               meal_irregular: bool = False) -> dict:
    """Paper Algorithm 1. `modules` is the candidate symptom set S (already merged
    across drugs by canonical concept). `prior_reports` is H: the patient's prior
    symptom reports (free text). Returns {"Q": survey items, "L": full ranked list}."""
    a, b, th, d = weights
    total = a + b + th + d
    a, b, th, d = (a / total, b / total, th / total, d / total) if total else (0.25, 0.25, 0.25, 0.25)
    # H: how often each concept appears in prior reports
    report_counts: dict[str, int] = {}
    for rep in prior_reports or []:
        for key in match_complaint(rep):
            report_counts[key] = report_counts.get(key, 0) + 1
    max_reports = max(report_counts.values(), default=0)
    max_trig = max((len(m["triggering_medications"]) for m in modules), default=1) or 1
    L = []
    for m in modules:
        A = len(m["triggering_medications"]) / max_trig
        V = _severity_score(m)
        src_f = float(m.get("freq_score", 0.5))
        h_f = report_counts.get(m["key"], 0) / max_reports if max_reports else 0.0
        F = (src_f + h_f) / 2 if prior_reports else src_f   # mean of available frequency sources
        C = min(1.0, 0.5 * _condition_hits(m["key"], conditions, age, meal_irregular))
        P = a * A + b * V + th * F + d * C
        urgent = m["tier"] == "serious" and _URGENCY_RANK.get(m["key"]) == 0
        L.append({**m, "scores": {"A": round(A, 3), "V": V, "F": round(F, 3), "C": C},
                  "priority": round(P, 4), "urgent": urgent})
    if red_flag_bypass:
        L.sort(key=lambda x: (not x["urgent"], -x["priority"], x["key"]))
    else:
        L.sort(key=lambda x: (-x["priority"], x["key"]))
    Q = L[:k]
    if retain_all_red_flags:
        Q += [x for x in L[k:] if x["urgent"]]
    return {"Q": Q, "L": L, "S_size": len(modules)}


def select_top_serious(modules: list[dict], n: int = 2) -> list[dict]:
    """Legacy helper kept for compatibility: n highest-urgency serious modules."""
    serious = [m for m in modules if m["tier"] == "serious"]

    def sort_key(m: dict) -> tuple:
        urgency = _URGENCY_RANK.get(m["key"], len(_URGENCY_RANK) + 1)
        return (urgency, -len(m["triggering_medications"]))

    return sorted(serious, key=sort_key)[:n]


def _classify(item_text: str) -> str | None:
    lowered = item_text.lower()
    if any(s in lowered for s in _SKIP_SUBSTRINGS):
        return None
    for key in _KEY_ORDER:
        if any(term in lowered for term in CANONICAL_ADE[key]["match"]):
            return key
    return None


def _match_drug_rule(drug_name: str) -> dict | None:
    name_lower = drug_name.lower()
    for rule in ADVERSE_EFFECT_RULES:
        if any(token in name_lower for token in rule["match"]):
            return rule
    return None


# LLM symptom *selection* is off: candidate symptoms come only from the
# rule table and SIDER (deterministic). The LLM-curated cache is kept for
# reference but no longer decides what patients are asked.
USE_LLM_SYMPTOM_SELECTION = False
SIDER_FALLBACK_MAX = 6
_SUPPLEMENT_TERMS = ("vitamin", "calcium", "multivitamin", "fish oil", "omega", "magnesium",
                    "zinc", "iron", "supplement")

_GENERIC_LLM_ROUTINE_FOLLOWUP = [{"id": "duration", "type": "choice",
    "text": "How long has this been going on?",
    "options": ["A few days", "A few weeks", "Longer"]}]


def _sider_fallback(med_name: str) -> list[tuple[str, bool, float]]:
    """For drugs with no rule: map SIDER effects onto catalog concepts.
    Keeps effects with a reported frequency >= 1%, capped at SIDER_FALLBACK_MAX.
    Supplements are skipped. Returns (key, is_important, freq_score)."""
    if any(re.search(rf"\b{t}\b", med_name.lower()) for t in _SUPPLEMENT_TERMS):
        return []   # SIDER matches for supplements (e.g. vitamin D analogues) are noise
    try:
        from ade_utils import lookup_sider_ades, parse_frequency_value
        effects = lookup_sider_ades(med_name)
    except Exception as exc:
        log.warning("SIDER fallback failed for %s: %s", med_name, exc)
        return []
    best: dict[str, float] = {}
    for e in effects:
        key = _classify(str(e.get("side_effect", "")))
        if not key:
            continue
        f = parse_frequency_value(e.get("frequency", ""))
        if f < 0.01:   # need a reported frequency of at least 1%, serious or not
            continue
        best[key] = max(best.get(key, 0.0), f)
    ranked = sorted(best.items(), key=lambda kv: (CANONICAL_ADE[kv[0]]["tier"] != "serious", -kv[1]))
    out = []
    for key, f in ranked[:SIDER_FALLBACK_MAX]:
        fs = 1.0 if f >= 0.10 else 0.6 if f >= 0.01 else 0.3
        out.append((key, CANONICAL_ADE[key]["tier"] == "serious", fs))
    return out


def generate_survey_modules(medications: list[dict]) -> list[dict]:
    """Build deduplicated ADE modules for a patient's medication list.

    Sources, all deterministic:
    - the curated drug-class rule table (ade_utils.ADVERSE_EFFECT_RULES)
    - SIDER, for drugs the rule table does not cover
    - (optional, off by default) the LLM-curated SIDER cache

    Returns module dicts:
      {key, tier, question, type, extra_followups, triggering_medications, freq_score}
    """
    modules: dict[str, dict] = {}
    llm_keys_seen: list[str] = []

    for med in medications:
        med_name = (med.get("name") or "").strip()
        if not med_name:
            continue

        rule = _match_drug_rule(med_name)
        if rule:
            for item in rule.get("common", []):
                key = _classify(item)
                if key:
                    _add_occurrence(modules, key, med_name, is_important=False, freq_score=1.0)
            for item in rule.get("important", []):
                key = _classify(item)
                if key:
                    _add_occurrence(modules, key, med_name, is_important=True, freq_score=0.3)
        else:
            for key, important, fs in _sider_fallback(med_name):
                _add_occurrence(modules, key, med_name, is_important=important, freq_score=fs)

        if not USE_LLM_SYMPTOM_SELECTION:
            continue
        from symptom_curation import get_curated_symptoms
        for item in get_curated_symptoms(med_name):
            term, tier, question = item.get("term", ""), item.get("tier", "routine"), item.get("question", "")
            if not term or not question:
                continue
            canon_key = _classify(term)
            if canon_key:
                _add_occurrence(modules, canon_key, med_name, is_important=(tier == "serious"), freq_score=0.5)
                continue
            llm_key = "llm_" + normalize_compact(term)
            if llm_key not in modules:
                modules[llm_key] = {
                    "key": llm_key, "tier": tier, "question": question, "type": "yes_no_unsure",
                    "extra_followups": [] if tier == "serious" else _GENERIC_LLM_ROUTINE_FOLLOWUP,
                    "triggering_medications": [], "freq_score": 0.5,
                }
                llm_keys_seen.append(llm_key)
            elif tier == "serious":
                modules[llm_key]["tier"] = "serious"
            if med_name not in modules[llm_key]["triggering_medications"]:
                modules[llm_key]["triggering_medications"].append(med_name)

    ordered = [modules[k] for k in _KEY_ORDER if k in modules]
    ordered += [modules[k] for k in llm_keys_seen if k in modules]
    return ordered


def _add_occurrence(modules: dict, key: str, med_name: str, is_important: bool, freq_score: float = 0.5):
    catalog_entry = CANONICAL_ADE[key]
    if key not in modules:
        tier = "serious" if (catalog_entry["tier"] == "serious" or is_important) else "routine"
        modules[key] = {
            "key": key,
            "tier": tier,
            "question": catalog_entry["text"],
            "type": catalog_entry["type"],
            "extra_followups": catalog_entry.get("extra_followups", []),
            "triggering_medications": [],
            "freq_score": freq_score,
        }
    else:
        if is_important or catalog_entry["tier"] == "serious":
            modules[key]["tier"] = "serious"
        modules[key]["freq_score"] = max(modules[key].get("freq_score", 0.0), freq_score)

    if med_name not in modules[key]["triggering_medications"]:
        modules[key]["triggering_medications"].append(med_name)
