"""
Module 1: Download medical documents for T2DM and drug safety
Run this first to get the knowledge base documents
"""

import os
import requests
from pathlib import Path
import urllib.parse

def create_document_directory():
    """Create directory for storing documents"""
    doc_dir = Path("documents")
    doc_dir.mkdir(exist_ok=True)
    return doc_dir

def download_ada_guidelines():
    """Download ADA Standards of Care in Diabetes"""
    print("Downloading ADA Diabetes Guidelines...")
    
    # ADA guidelines are freely available
    ada_urls = {
        "ada_2024_standards_of_care.pdf": "https://diabetesjournals.org/care/article/47/Supplement_1/S1/153953/Standards-of-Care-in-Diabetes-2024",
        "ada_pharmacologic_approaches.pdf": "https://diabetesjournals.org/care/article/47/Supplement_1/S158/153950/9-Pharmacologic-Approaches-to-Glycemic-Treatment"
    }
    
    doc_dir = Path("documents")
    
    for filename, url in ada_urls.items():
        filepath = doc_dir / filename
        if not filepath.exists():
            print(f"  Note: {filename} requires manual download from:")
            print(f"  {url}")
            print(f"  Please save to: {filepath}\n")
    
    return doc_dir

def create_clinical_notes():
    """Create structured clinical notes for RAG (fallback if downloads unavailable)"""
    print("\nCreating clinical knowledge base notes...")
    
    clinical_knowledge = {
        "metformin_adr.txt": """
        METFORMIN - Adverse Drug Reactions and Safety Information
        
        Common Adverse Reactions (incidence >5%):
        - Gastrointestinal: Nausea, vomiting, diarrhea, abdominal pain, loss of appetite
        - Onset often occurs within first 2-4 weeks of therapy
        - Up to 20% of patients experience GI intolerance initially
        - Extended-release formulation may improve tolerability
        
        Serious Adverse Reactions:
        - Lactic acidosis (rare but fatal in 50% of cases)
        - Risk factors: renal impairment (eGFR <30), hepatic disease, sepsis, dehydration, age >80
        - Symptoms of lactic acidosis: malaise, myalgias, respiratory distress, abdominal pain, hypothermia
        
        Contraindications:
        - eGFR <30 mL/minute/1.73m²
        - Metabolic acidosis (diabetic ketoacidosis)
        - Severe hepatic impairment
        - Acute conditions that increase risk of lactic acidosis
        
        Drug Interactions:
        - Contrast dye: Discontinue metformin 48 hours before and after iodinated contrast
        - Cimetidine: May increase metformin levels
        - Diuretics: May increase risk of lactic acidosis
        - Topiramate: May increase metformin levels
        
        Clinical Pearls:
        - Titrate dose slowly to minimize GI side effects
        - Take with meals to reduce GI symptoms
        - Monitor renal function annually (or more frequently if risk factors)
        - Vitamin B12 deficiency can occur with long-term use (>5 years)
        """,
        
        "glipizide_adr.txt": """
        GLIPIZIDE (Sulfonylurea) - Adverse Drug Reactions and Safety Information
        
        Common Adverse Reactions:
        - Hypoglycemia (most significant risk, occurs in 2-5% of patients)
        - Weight gain (2-5 kg on average)
        - Gastrointestinal: nausea, heartburn, fullness
        - Dermatologic: rash, urticaria (1.5%)
        
        Severe Adverse Reactions:
        - Severe hypoglycemia leading to coma or seizures
        - Hepatic porphyria
        - Disulfiram-like reactions with alcohol
        - SIADH and hyponatremia (especially in elderly)
        
        Risk Factors for Hypoglycemia:
        - Missed meals or delayed eating
        - Increased physical activity without calorie adjustment
        - Renal impairment
        - Hepatic impairment
        - Age >65 years
        - Concomitant use of other antidiabetic agents
        
        Hypoglycemia Symptoms (Symptom onset at glucose <70 mg/dL):
        - Autonomic: sweating, palpitations, tremor, hunger, anxiety
        - Neuroglycopenic: confusion, drowsiness, behavioral changes, visual disturbances
        - Severe: seizure, coma
        
        Drug Interactions Increasing Hypoglycemia Risk:
        - Other antidiabetics (insulin, metformin, SGLT2 inhibitors)
        - Beta-blockers (mask symptoms)
        - ACE inhibitors
        - MAO inhibitors
        - NSAIDs (high dose)
        - Fluconazole
        - Alcohol
        
        Drug Interactions Decreasing Efficacy:
        - Thiazide diuretics
        - Corticosteroids
        - Estrogens
        - Phenytoin
        - Rifampin
        
        Clinical Management:
        - Start at lowest effective dose (2.5-5 mg/day)
        - Educate patient on hypoglycemia recognition and treatment (Rule of 15)
        - Consider discontinuation if HbA1c targets not met after 6 months
        """,
        
        "insulin_adr.txt": """
        INSULIN - Adverse Drug Reactions and Safety Information
        
        Common Adverse Reactions:
        - Hypoglycemia (most common, frequency depends on regimen intensity)
        - Injection site reactions (erythema, swelling, pruritus - 2-5%)
        - Lipohypertrophy (from repeated injection at same site)
        - Weight gain (2-4 kg in first year)
        
        Hypoglycemia Classification:
        - Level 1 (mild): glucose 54-70 mg/dL, autonomic symptoms
        - Level 2 (clinically significant): glucose <54 mg/dL
        - Level 3 (severe): altered mental/physical status requiring assistance
        
        Insulin-Specific Risks:
        - Nocturnal hypoglycemia (often asymptomatic)
        - Dawn phenomenon (morning hyperglycemia)
        - Somogyi effect (rebound hyperglycemia after nocturnal hypoglycemia)
        
        Key Safety Points:
        - Basal insulin (glargine, detemir, degludec) - lower hypoglycemia risk
        - Prandial insulin - higher hypoglycemia risk, especially if meal skipped
        - Mixing insulins requires proper technique
        - Never use expired insulin or insulin that has been frozen
        
        Patient Education Priorities:
        - Proper injection technique and site rotation
        - Sick day management (never stop insulin during illness)
        - Hypoglycemia treatment (15g rapid-acting carbohydrate, recheck in 15 minutes)
        - When to call provider (glucose >400, severe hypoglycemia, DKA symptoms)
        """,
        
        "t2dm_diagnostic_criteria.txt": """
        TYPE 2 DIABETES MELLITUS - Diagnostic Criteria (ADA 2024)
        
        Diagnosis can be made with ANY of the following:
        1. HbA1c ≥6.5% (48 mmol/mol)
        2. Fasting plasma glucose ≥126 mg/dL (7.0 mmol/L)
        3. 2-hour plasma glucose ≥200 mg/dL (11.1 mmol/L) during OGTT
        4. Random plasma glucose ≥200 mg/dL (11.1 mmol/L) with classic symptoms
        
        Prediabetes (Increased risk for diabetes):
        - HbA1c 5.7-6.4% (39-47 mmol/mol)
        - Fasting glucose 100-125 mg/dL (5.6-6.9 mmol/L)
        - 2-hour OGTT 140-199 mg/dL (7.8-11.0 mmol/L)
        
        Screening Recommendations:
        - All adults beginning at age 35 years
        - Earlier (any age) if overweight/obese with ≥1 risk factor:
          * Family history (first-degree relative)
          * High-risk race/ethnicity
          * History of CVD or hypertension
          * HDL <35, triglycerides >250
          * PCOS or acanthosis nigricans
          * History of gestational diabetes
          
        Initial Evaluation for Newly Diagnosed T2DM:
        - Confirm diagnosis with repeat testing
        - Assess glycemic status (HbA1c, CGM if indicated)
        - Evaluate for complications (retinal exam, foot exam, urine albumin)
        - Screen for comorbidities (ASCVD, HF, CKD)
        - Review medication appropriateness
        """,
        
        "t2dm_treatment_algorithm.txt": """
        TYPE 2 DIABETES TREATMENT ALGORITHM (ADA 2024)
        
        First-line Therapy (ALL patients):
        - Metformin (unless contraindicated)
        - Comprehensive lifestyle modification (nutrition, exercise, weight loss)
        
        Add-on Therapy Considerations (based on comorbidities):
        
        For Patients with ASCVD or High Risk:
        - GLP-1 RA with proven CVD benefit (liraglutide, semaglutide)
        - SGLT2 inhibitor with proven CVD benefit (empagliflozin, canagliflozin)
        
        For Patients with Heart Failure:
        - SGLT2 inhibitor (empagliflozin, dapagliflozin)
        
        For Patients with CKD:
        - SGLT2 inhibitor (if eGFR ≥20)
        - GLP-1 RA for additional kidney protection
        
        For Patients Requiring Weight Loss:
        - Semaglutide (highest efficacy)
        - Liraglutide
        - Tirzepatide (dual GIP/GLP-1 RA)
        
        Intensification Options if HbA1c >1.5% above target:
        - Basal insulin (glargine, degludec)
        - Add GLP-1 RA before or with insulin
        
        Glycemic Targets:
        - HbA1c <7% for most non-pregnant adults
        - HbA1c <8% for those with limited life expectancy or complications
        - Less stringent (<8-8.5%) for those with severe hypoglycemia or advanced disease
        
        Monitoring:
        - HbA1c every 3-6 months
        - CGM for those on insulin or with hypoglycemia unawareness
        """,
        
        "clinical_onboarding_questions.txt": """
        CRITICAL ONBOARDING QUESTIONS for T2DM Patients
        
        Medication Safety Screening - Must Ask:
        1. "Since starting [MEDICATION NAME], have you noticed any new or unusual symptoms?"
           (Open-ended catches 70% more adverse events than checklists)
        
        2. "Have you ever had any medication that caused an allergic reaction?"
        
        3. "Do you ever check your blood sugar at home? What numbers do you typically see?"
        
        4. "Have you ever had a 'low blood sugar' reaction? What symptoms did you experience?"
        
        5. "Do you have any medical conditions affecting your liver or kidneys?"
        
        Medication Adherence Assessment:
        - "How often do you miss doses of your diabetes medication?"
        - "Do you ever stop taking your medication when you feel better?"
        - "What concerns do you have about your medications?"
        
        Hypoglycemia Risk Assessment (for sulfonylureas/insulin):
        - "Do you eat regular meals? Do you ever skip meals?"
        - "Do you check your blood sugar before driving?"
        - "Have you had any falls or accidents that might be related to low blood sugar?"
        
        Metformin-Specific Questions:
        - "Have you experienced nausea, diarrhea, or stomach upset since starting metformin?"
        - "Do you take metformin with meals (to reduce GI side effects)?"
        
        Red Flags Requiring Immediate Follow-up:
        - Chest pain, shortness of breath
        - Vision changes (possible proliferative retinopathy)
        - Numbness or tingling in feet (neuropathy)
        - Foot ulcer or infection
        - Unexplained weight loss
        - Frequent urination or thirst (hyperglycemia)
        - Confusion or unconsciousness (severe hypoglycemia)
        """
    }
    
    doc_dir = Path("documents")
    
    for filename, content in clinical_knowledge.items():
        filepath = doc_dir / filename
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(content)
        print(f"  Created: {filename}")
    
    return doc_dir

def download_drug_labels():
    """Create drug safety database"""
    print("\nCreating drug safety database...")
    
    drug_database = {
        "drug_safety_db.txt": """
        DRUG SAFETY DATABASE - T2DM Medications
        
        Metformin:
        - ATC: A10BA02
        - Class: Biguanide
        - Common ADRs: Diarrhea (10-20%), nausea (5-10%), abdominal pain (5-10%)
        - Severe ADRs: Lactic acidosis (0.03 cases/1000 patient-years)
        - Contraindications: eGFR <30, metabolic acidosis, severe liver disease
        - Half-life: 6.2 hours
        
        Glipizide:
        - ATC: A10BB07
        - Class: Sulfonylurea (second generation)
        - Common ADRs: Hypoglycemia (2-5%), weight gain (2-5kg)
        - Severe ADRs: Severe hypoglycemia (0.3-0.5 episodes/patient-year)
        - Half-life: 2-5 hours
        - Renal adjustment: Use with caution if eGFR <60
        
        Insulin Glargine:
        - ATC: A10AE04
        - Class: Long-acting insulin analog
        - Common ADRs: Hypoglycemia (frequent), weight gain
        - Onset: 1-2 hours
        - Duration: 20-24 hours
        - Peak: No pronounced peak
        
        Sitagliptin:
        - ATC: A10BH01
        - Class: DPP-4 inhibitor
        - Common ADRs: Headache (5%), nasopharyngitis (5%)
        - Severe ADRs: Acute pancreatitis (rare), arthralgia
        - Half-life: 12 hours
        
        Empagliflozin:
        - ATC: A10BK03
        - Class: SGLT2 inhibitor
        - Common ADRs: Genital mycotic infections (5-10%), UTIs (5%)
        - Severe ADRs: Euglycemic DKA, Fournier's gangrene
        - Half-life: 12.5 hours
        - Renal adjustment: Not recommended if eGFR <30
        
        Semaglutide:
        - ATC: A10BJ06
        - Class: GLP-1 receptor agonist
        - Common ADRs: Nausea (15-20%), vomiting (5-10%), diarrhea (10%)
        - Severe ADRs: Pancreatitis, gallbladder disease
        - Half-life: 7 days (weekly injection)
        """
    }
    
    doc_dir = Path("documents")
    
    for filename, content in drug_database.items():
        filepath = doc_dir / filename
        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(content)
        print(f"  Created: {filename}")
    
    return doc_dir

def main():
    """Main function to download all documents"""
    print("=" * 60)
    print("T2DM Clinical Tool - Document Downloader")
    print("=" * 60)
    
    # Create directory
    doc_dir = create_document_directory()
    
    # Create clinical notes (fallback knowledge base)
    create_clinical_notes()
    
    # Create drug safety database
    download_drug_labels()
    
    # ADA guidelines info
    download_ada_guidelines()
    
    print("\n" + "=" * 60)
    print("DOCUMENT SETUP COMPLETE!")
    print("=" * 60)
    print("\nDocuments created in 'documents/' folder:")
    for file in Path("documents").glob("*.txt"):
        print(f"  - {file.name}")
    print("\nFor ADA guidelines, please manually download from:")
    print("  https://diabetesjournals.org/care/issue/47/Supplement_1")
    print("\nNext step: Run '2_build_knowledge_base.py documents' (add --upload to write to Pinecone)")

if __name__ == "__main__":
    main()