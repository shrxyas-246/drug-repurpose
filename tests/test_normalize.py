"""Entity recognition: the failures here are the ones that fake a discovery."""
from __future__ import annotations

from bio_arb.models import EntityKind, SourceType
from bio_arb.normalize.ambiguity import (
    is_blocked,
    is_generic_disease,
    requires_case_match,
    sentence_bounds,
    window_has_cue,
)
from bio_arb.normalize.lexicon import Lexicon, depluralise, normalise_key

from .conftest import ALS, ERMAP, PAH, SILDENAFIL, make_evidence


class TestMatching:
    def test_longest_match_wins(self, lexicon: Lexicon):
        hits = lexicon.match("treatment of pulmonary arterial hypertension with sildenafil")
        surfaces = {m.surface for m in hits}
        assert "pulmonary arterial hypertension" in surfaces
        assert all(m.entity.id != "MONDO:0000001" for m in hits)

    def test_matches_do_not_overlap(self, lexicon: Lexicon):
        hits = lexicon.match("pulmonary arterial hypertension")
        assert len(hits) == 1
        assert hits[0].entity.id == PAH.id

    def test_brand_name_collapses_to_ingredient(self, lexicon: Lexicon):
        hits = lexicon.match("Viagra improved outcomes")
        assert hits[0].entity.id == SILDENAFIL.id

    def test_plural_forms_resolve(self, lexicon: Lexicon):
        assert depluralise("therapies") == "therapy"
        assert depluralise("diagnoses") == "diagnosis"
        assert depluralise("diseases") == "disease"
        assert normalise_key("Non-Small  Cell") == "non small cell"


class TestCaseSensitivity:
    """ALS is a disease; als is not. This rule stops phantom neurology."""

    def test_acronym_requires_exact_case(self, lexicon: Lexicon):
        assert any(m.entity.id == ALS.id for m in lexicon.match("patients with ALS"))
        assert not any(m.entity.id == ALS.id for m in lexicon.match("gemessen als wert"))

    def test_long_lowercase_terms_are_case_insensitive(self, lexicon: Lexicon):
        assert any(
            m.entity.id == SILDENAFIL.id for m in lexicon.match("Sildenafil was given")
        )

    def test_requires_case_match_rules(self):
        assert requires_case_match("ALS")
        assert requires_case_match("MS")
        assert requires_case_match("CoQ10")
        assert not requires_case_match("sildenafil")


class TestAmbiguityBlocking:
    def test_generic_diseases_blocked(self):
        for term in ("disease", "syndrome", "condition", "cancer", "disorder"):
            assert is_generic_disease(term), term
        assert not is_generic_disease("pulmonary arterial hypertension")

    def test_common_words_blocked_as_drugs(self):
        for word in ("water", "gold", "honey", "placebo"):
            assert is_blocked("drug", word), word
        assert not is_blocked("drug", "sildenafil")

    def test_short_gene_aliases_rejected(self, lexicon: Lexicon):
        """SC is an ERMAP alias and a common abbreviation for a study drug."""
        assert not any(
            m.entity.id == ERMAP.id
            for m in lexicon.match("response to SC was assessed")
        )

    def test_two_letter_gene_symbols_blocked_outright(self):
        assert is_blocked("gene", "SC")
        assert is_blocked("gene", "CAT")          # ordinary word
        assert not is_blocked("gene", "TP53")


class TestNegation:
    def test_negation_does_not_cross_sentences(self):
        text = (
            "Sildenafil did not improve exercise tolerance. "
            "However, sildenafil increased coronary flow reserve."
        )
        second = text.index("sildenafil increased")
        left, right = sentence_bounds(text, second, second + 10)
        assert "did not improve" not in text[left:right]
        assert not window_has_cue(text, second, second + 10, ("did not improve",))

    def test_negation_cue_found_in_own_sentence(self):
        text = "The trial showed no benefit of drug X in disease Y."
        idx = text.index("drug X")
        assert window_has_cue(text, idx, idx + 6, ("showed no", "no benefit"))

    def test_negated_mentions_still_counted_as_entities(self, normalizer):
        ev = make_evidence("Sildenafil showed no benefit in multiple myeloma")
        normalizer.annotate(ev)
        names = {e.name for e in ev.entities()}
        assert "sildenafil" in names and "multiple myeloma" in names
        assert any(m.negated for m in ev.mentions)


class TestStructuredFields:
    def test_trial_fields_resolve_directly(self, normalizer):
        ev = make_evidence(
            "A Study of Sildenafil",
            "Conditions: pulmonary arterial hypertension. Interventions: sildenafil citrate.",
            source_type=SourceType.TRIAL,
            meta={
                "conditions": ["Pulmonary Arterial Hypertension"],
                "interventions": ["sildenafil citrate 20mg"],
            },
        )
        normalizer.annotate(ev)
        sections = {m.section for m in ev.mentions}
        assert "condition" in sections and "intervention" in sections
        assert PAH in ev.entities(EntityKind.DISEASE)
        assert SILDENAFIL in ev.entities(EntityKind.DRUG)
