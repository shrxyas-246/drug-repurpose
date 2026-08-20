"""Ambiguity control for dictionary matching.

Dictionary NER over RxNorm/MONDO/HGNC is fast and inspectable, but it fails in
three well-known ways, and each failure manufactures fake signals:

  1. Ordinary English words are real RxNorm ingredients ("water", "gold", "air",
     "honey"). Left alone they co-occur with everything and dominate enrichment.
  2. Gene symbols collide with words and abbreviations ("CAT", "MET", "SET",
     "REST", "SARS" is an alias of the seryl-tRNA synthetase gene SARS1).
  3. Very generic disease terms ("disease", "syndrome", "infection") pair with
     every drug in the corpus and produce nothing a scientist would read.

The rules here are deliberately blunt and inspectable rather than learned: a
suppressed match is a decision we can point at and defend.
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# 1. drug-name / English-word collisions (all real RxNorm ingredient names)
# ---------------------------------------------------------------------------

DRUG_STOPWORDS: frozenset[str] = frozenset(
    {
        # elements / materials sold as ingredients
        "water", "air", "oxygen", "nitrogen", "helium", "hydrogen", "carbon",
        "gold", "silver", "iron", "tin", "lead", "zinc", "copper", "sulfur",
        "mercury", "aluminum", "aluminium", "calcium", "sodium", "potassium",
        "magnesium", "phosphorus", "iodine", "chlorine", "boron", "silicon",
        "talc", "clay", "kaolin", "charcoal", "coal tar", "petrolatum",
        # foodstuffs and botanicals
        "honey", "sugar", "starch", "lactose", "sucrose", "glucose", "dextrose",
        "milk", "egg", "wheat", "corn", "rice", "oat", "barley", "rye", "soy",
        "soybean", "peanut", "almond", "walnut", "cashew", "sesame", "mustard",
        "garlic", "onion", "ginger", "lemon", "orange", "apple", "banana",
        "tomato", "potato", "carrot", "celery", "cabbage", "spinach", "pepper",
        "salt", "vinegar", "coffee", "tea", "cocoa", "chocolate", "yeast",
        "olive oil", "castor oil", "mineral oil", "cottonseed oil", "corn oil",
        # allergen extracts (RxNorm carries these as ingredients)
        "cat hair", "dog hair", "house dust", "dust mite", "cattle hair",
        "horse hair", "feathers", "tobacco", "cotton", "wool", "latex",
        # pharmacologically inert / vehicle terms
        "placebo", "saline", "sterile water", "alcohol", "ethanol", "glycerin",
        "glycerol", "paraffin", "wax", "gelatin", "cellulose", "pectin",
        # words that are also ingredients but never mean the drug in prose
        "gas", "ice", "smoke", "sun", "light", "heat", "cold", "dust",
        # Salts and counterions. RxNorm lists these as ingredients, so
        # "sildenafil citrate" matched "sildenafil" and then separately
        # "citrate", which then scored its own signal against erectile
        # dysfunction. The salt is never the subject of a repurposing claim.
        "citrate", "hydrochloride", "sulfate", "sulphate", "tartrate",
        "maleate", "mesylate", "besylate", "succinate", "phosphate",
        "acetate", "carbonate", "bicarbonate", "chloride", "bromide",
        "nitrate", "oxide", "hydroxide", "gluconate", "lactate", "malate",
        "oxalate", "stearate", "palmitate", "benzoate", "salicylate",
        "dihydrate", "monohydrate", "hemihydrate", "sodium chloride",
        # Endogenous molecules and organisms that RxNorm lists as
        # ingredients. In prose they are the subject matter, not a therapy:
        # "cholesterol -> metabolic disease" and "Helicobacter pylori ->
        # peptic ulcer disease" both outscored real signals.
        "cholesterol", "insulin", "glucagon", "albumin", "collagen",
        "creatinine", "bilirubin", "hemoglobin", "haemoglobin", "urea",
        "helicobacter pylori", "escherichia coli", "staphylococcus aureus",
        "mycobacterium tuberculosis", "candida albicans", "influenza virus",
    }
)

# ---------------------------------------------------------------------------
# 2. gene symbols that are ordinary words / common abbreviations
# ---------------------------------------------------------------------------

GENE_STOPWORDS: frozenset[str] = frozenset(
    {
        "CAT", "MET", "SET", "REST", "CAR", "ACHE", "IMPACT", "MICE", "AGO",
        "SHE", "WAS", "MAX", "BAD", "CAD", "FAT", "GC", "ITCH", "LARGE", "NHS",
        "PARK", "PLAN", "POLE", "SCAR", "STAR", "TH", "VIP", "YES", "ARC",
        "CAMP", "TANK", "SDS", "PIGS", "HR", "MS", "AR", "PC", "CS", "OR",
        "AN", "AS", "AT", "BE", "BY", "GO", "IF", "IN", "IS", "IT", "NO",
        "ON", "SO", "TO", "UP", "US", "WE", "ID", "OK", "PM", "AM",
        # virus/disease abbreviations that are also gene aliases
        "SARS", "MERS", "HIV", "AIDS", "COPD", "TB",
        # assay / method abbreviations
        "PCR", "ELISA", "MRI", "CT", "PET", "DNA", "RNA", "ATP", "GDP", "GTP",
        "BMI", "ICU", "OS", "PFS", "RR", "OR2", "CI", "SD", "SE",
        # clinical/biochemical abbreviations that collide with gene aliases
        "PDE", "SC", "ED", "CV", "BP", "LV", "RV", "PA", "PD", "MI", "HF",
        "CAD", "CHF", "COX", "NO", "GI", "IV", "PO", "QT", "EF", "AE",
        "SCI", "TIA", "AKI", "CKD", "ARDS", "NYHA", "ECG", "EEG", "BMD",
    }
)

# ---------------------------------------------------------------------------
# 3. disease terms too generic to be a repurposing hypothesis
# ---------------------------------------------------------------------------

GENERIC_DISEASES: frozenset[str] = frozenset(
    {
        "disease", "diseases", "disorder", "disorders", "syndrome", "syndromes",
        "infection", "infections", "infectious disease", "inflammation",
        "injury", "injuries", "wound", "pain", "fever", "symptom", "symptoms",
        "complication", "complications", "abnormality", "deficiency",
        "toxicity", "poisoning", "intoxication", "overdose", "adverse event",
        "death", "mortality", "rare disease",
        "genetic disease", "hereditary disease", "acquired disease",
        "chronic disease", "acute disease", "neoplasm", "benign neoplasm",
        "tumor", "tumour", "mass", "lesion", "growth", "sepsis",
        "cell type cancer", "organ system cancer", "cancer",
        # MONDO:0000001 ("disease") carries these as exact synonyms; without
        # them the root of the whole ontology matches ordinary prose.
        "condition", "conditions", "medical condition", "disease or disorder",
        "other disease", "clinical finding",
        "carcinoma", "sarcoma", "syndromic disease",
    }
)

# terms that are legitimate but so broad that a pair with them is not a
# repurposing hypothesis at the level we surface
_LOW_SPECIFICITY_HINTS = re.compile(
    r"^(disease|disorder|syndrome|infection|neoplasm|cancer|carcinoma)( of.*)?$",
    re.IGNORECASE,
)


# MONDO carries veterinary branches whose *labels* collide with the human
# concept through synonyms: "plasma cell myeloma, non-human animal" lists
# "multiple myeloma" as an exact synonym, so an untreated lexicon resolves the
# thalidomide myeloma literature to a veterinary concept.
_SPECIES_SUFFIX = re.compile(
    r",\s*(non-human animal|domestic cat|cat|dog|horse|macaque|sheep|cattle|"
    r"cow|pig|mouse|rat|rabbit|ferret|primate|bird|chicken|fish)$",
    re.IGNORECASE,
)

# Depth in the MONDO is_a hierarchy below which a term is ontology scaffolding
# rather than a diagnosis: "metabolic disease", "inflammatory disease" and
# "ulcer disease" all sit at depth 3, while "peptic ulcer disease" is 4,
# "Parkinson disease" 5 and "pulmonary arterial hypertension" 8. Pairs built on
# scaffolding terms outranked every real signal in the first backtest.
MIN_DISEASE_DEPTH = 4


def is_species_specific(name: str) -> bool:
    return bool(_SPECIES_SUFFIX.search(name.strip()))


def is_generic_disease(name: str) -> bool:
    n = name.strip().lower()
    if n in GENERIC_DISEASES or bool(_LOW_SPECIFICITY_HINTS.match(n)):
        return True
    return is_species_specific(n)


def requires_case_match(surface: str) -> bool:
    """Acronyms and very short terms must match case exactly.

    "ALS" is amyotrophic lateral sclerosis; "als" is not. "MS" is multiple
    sclerosis; "ms" is milliseconds. Without this rule the corpus fills with
    phantom neurology.
    """
    stripped = surface.replace("-", "").replace(" ", "")
    if len(stripped) <= 4:
        return True
    if stripped.isupper():
        return True
    # mixed-case internal capitals, e.g. "CoQ10"
    return any(c.isupper() for c in stripped[1:])


def is_blocked(kind: str, surface: str) -> bool:
    """Final gate applied to every candidate dictionary hit."""
    s = surface.strip()
    low = s.lower()
    if len(s) < 3 and not s.isupper():
        return True
    if kind == "drug":
        return low in DRUG_STOPWORDS
    if kind == "gene":
        # two-letter "symbols" (SC, ED, PA) are almost always prose
        # abbreviations rather than the gene, whatever their case
        return len(s) < 3 or s.upper() in GENE_STOPWORDS
    if kind == "disease":
        return is_generic_disease(low)
    return False


# ---------------------------------------------------------------------------
# negation cues
# ---------------------------------------------------------------------------

# Cues kept deliberately narrow. Wide cues such as "without" or "lack of"
# fired on safety statements and patient-nonresponse prose ("failed to respond
# to a home trial of sildenafil"), which is not evidence against a hypothesis.
NEGATION_CUES = (
    "no evidence", "not associated", "no association", "no significant",
    "not significantly", "no effect", "no benefit", "no difference",
    "did not improve", "did not reduce", "was ineffective", "were ineffective",
    "showed no", "found no", "failed to demonstrate", "failed to show",
    "does not appear", "did not differ", "ruled out",
)

CONTRADICTION_CUES = (
    "no evidence", "no association", "failed to", "no benefit", "ineffective",
    "no significant", "did not improve", "no difference", "negative trial",
    "did not reduce", "no effect", "lack of efficacy", "terminated for futility",
    "futility", "worse outcomes", "increased mortality", "harm",
    "contradict", "refute", "does not support", "no clinical benefit",
)


_SENTENCE_END = re.compile(r"[.!?]\s|\n")


def sentence_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    """The sentence containing [start, end).

    Negation and contradiction do not cross sentence boundaries. A fixed
    character window does, which is how "sildenafil does not modify exercise
    tolerance. However, sildenafil does increase coronary flow reserve" ended up
    marking the positive clause as negated too.
    """
    left = 0
    for m in _SENTENCE_END.finditer(text[:start]):
        left = m.end()
    right = len(text)
    m = _SENTENCE_END.search(text, end)
    if m:
        right = m.start()
    return left, right


def window_has_cue(text: str, start: int, end: int, cues: tuple[str, ...],
                   before: int = 90, after: int = 40) -> bool:
    """Look for a cue phrase in the sentence containing a mention.

    `before`/`after` cap how far the search reaches inside that sentence, so a
    very long sentence still cannot link a cue to a distant mention.
    """
    left, right = sentence_bounds(text, start, end)
    left = max(left, start - before)
    right = min(right, end + after)
    if left >= right:
        return False
    return any(cue in text[left:right].lower() for cue in cues)
