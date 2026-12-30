"""Source-grounded cross-book lexical occurrence and Word Sense QA.

Uses the actual SourceBlock text from ALL v3 source named graphs. One
spelling (e.g. 'book') is not proof of one Word Sense: when independent
review is absent, answer UNKNOWN with source citations, never false merge.
"""
from __future__ import annotations

import re
from collections import Counter

from src.question_answering.service import QAResult, QAService
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.entity_linker import link_entities
from src.question_answering.intent_classifier import classify_intent
from src.question_answering.lexical_intent_v3 import parse_lexical_question


def _term_for_question(question: str) -> str | None:
    """Compatibility helper retained for regression tests.

    Use the same parser as the live QA intent route instead of duplicating
    regexes that can silently diverge from NLP behavior.
    """
    parsed = parse_lexical_question(question)
    return parsed.term if parsed is not None and parsed.intent == "COMPARE_WORD_SENSE" else None


def _sparql_for_term(term: str, graph_uris: list[str]) -> str:
    if not graph_uris:
        raise ValueError("No verified SourceDataset graphs to query")
    values = " ".join(f"<{graph}>" for graph in sorted(set(graph_uris)))
    # SPARQL literal encoding is independent of Python string interpolation.
    import json
    literal = json.dumps(term, ensure_ascii=True)
    return f"""PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT ?g ?block ?blockId ?pageNum ?label WHERE {{
  VALUES ?g {{ {values} }}
  GRAPH ?g {{
    ?block a ex:SourceBlock ;
           ex:sourceBlockId ?blockId ;
           ex:partOfPage ?page ;
           ex:labelEn ?label .
    ?page ex:pageNumber ?pageNum .
    FILTER(CONTAINS(LCASE(STR(?label)), {literal}))
  }}
}}
ORDER BY ?g ?pageNum ?blockId
LIMIT 1000"""


class SourceBackedV3QA(QAService):
    """Adds a conservative, multi-book Word Sense question to ordinary QA."""

    def ask(self, question: str) -> QAResult:
        from .grade_guard_v1 import unsupported_explicit_grade, grade_scope_message
        unsupported_grade = unsupported_explicit_grade(question)
        if unsupported_grade is not None:
            return QAResult(
                question=question,
                intent=IntentDecision("CLARIFICATION_NEEDED", 1.0,
                                      "explicit_grade_out_of_scope", action="clarify"),
                entities=link_entities(question), planned=None, sparql_query=None,
                rows=[], graphs=[], answer_text=grade_scope_message(unsupported_grade),
                error="grade_out_of_scope", context=self.context,
            )
        # An ambiguity is a pending typed multi-facet question. Resolve the
        # user's source selection before classifying a short '1'/'cả hai'
        # as an unrelated query; the chosen Unit is rechecked in Fuseki.
        from .lexical_review_status_v1 import lexical_review_status_answer
        status_answer = lexical_review_status_answer(question)
        if status_answer is not None:
            return QAResult(
                question=question, intent=IntentDecision("LEXICAL_REVIEW_STATUS", 1.0, "independent_attestation_query"),
                entities=link_entities(question), planned=None, sparql_query=None, rows=[], graphs=[],
                answer_text=status_answer, error=None, context=self.context,
            )
        from .source_unit_reverse_title_v3 import resume_pending_unit_title
        resumed = resume_pending_unit_title(self, question)
        if resumed is not None:
            return resumed
        # An English headword asked as 'X nằm trong lớp nào?' is NOT a Unit
        # title. Read the registered Wordlist membership before reverse-title
        # detection. This route never treats a word as a source Unit heading.
        from .source_wordlist_locations_v1 import (
            parse_wordlist_location, answer_wordlist_location,
        )
        word_location=parse_wordlist_location(question)
        if word_location is not None:
            return answer_wordlist_location(self,question,word_location)
        # Multi-Unit comparisons require independent source proof per Unit.
        # Route before single-Unit title/overview and generic intent fallback.
        from .source_unit_comparison_v1 import (
            parse_unit_comparison, answer_unit_comparison,
        )
        comparison = parse_unit_comparison(question)
        if comparison is not None:
            return answer_unit_comparison(self, question, comparison)
        # A long Unit question may request several pedagogical facets together.
        # Parse its full text BEFORE a word like "grammar" or "vocabulary"
        # triggers a narrow, single-section route and loses the other asks.
        from .source_unit_study_summary_v2 import parse_study_intent
        study_request = parse_study_intent(question)
        if study_request is not None:
            from .source_unit_title_v3 import (
                answer_unit_by_title, UnitTitleRequest,
            )
            return answer_unit_by_title(
                self, question, UnitTitleRequest(study_request.unit_number,True)
            )
        # Grade-wide curriculum overview is a roster of source-verified
        # Units; do not collapse a request about an entire class to Unit 1
        # or a Wordlist. Unit N still takes the more specific study route.
        from .source_grade_study_summary_v1 import (
            parse_grade_study_intent,answer_grade_study,
        )
        grade_study=parse_grade_study_intent(question)
        if grade_study is not None:
            return answer_grade_study(self,question,grade_study)
        # Named curriculum sections take precedence over generic Unit and word routes.
        from .curriculum_sections_v1 import parse_section
        section_request = parse_section(question)
        if section_request is not None:
            from .curriculum_answer_v1 import answer_section
            return answer_section(self, question, section_request)
        # Multi-fact request needs independent, same-PDF Unit-title and
        # English-sentence proofs. Handle before provenance/anaphora parsers.
        from .source_unit_multifact_v1 import (
            parse_unit_title_plus_sentence, answer_unit_title_plus_sentence,
        )
        multifact = parse_unit_title_plus_sentence(question)
        if multifact is not None:
            return answer_unit_title_plus_sentence(self, question, multifact)
        # A bare quoted Unit title may refer to several verified books.
        # Resolve candidate titles from Fuseki and ask which grade/volume,
        # rather than returning all 170 Units or guessing from chat context.
        from .source_unit_clarification_v1 import (
            parse_unit_clarification, answer_unit_clarification,
        )
        clarification_title = parse_unit_clarification(question)
        if clarification_title is not None:
            return answer_unit_clarification(self, question, clarification_title)
        from .source_unit_clarification_v1 import (
            parse_unit_title_locations, answer_unit_title_locations,
        )
        title_locations = parse_unit_title_locations(question)
        if title_locations is not None:
            return answer_unit_title_locations(self, question, title_locations)
        # An exhaustive Wordlist request has independent grade, ALL, 1
        # sentence/word and source requirements; a plain '1 câu' route
        # must not steal it as one unrelated sentence from the corpus.
        from .source_grade_vocabulary_examples_v1 import (
            parse_grade_vocabulary_all_examples,
            answer_grade_vocabulary_all_examples,
            resume_grade_vocabulary_all_examples,
        )
        continued = resume_grade_vocabulary_all_examples(self, question)
        if continued is not None:
            return continued
        grade_vocab = parse_grade_vocabulary_all_examples(question)
        if grade_vocab is not None:
            return answer_grade_vocabulary_all_examples(self, question, grade_vocab)
        # A quoted *Unit title* plus a request for examples/translation is
        # not a quoted WordSense. The generic multifacet parser otherwise
        # treats "For a better community" as one dictionary headword.
        # Only activate for an explicit Unit+quoted-name+topic question; keep
        # actual word meaning/IPA/multi-example requests on their original path.
        if re.search(r'(?i)\bunit\s*["“][A-Za-z]', question):
            from .source_unit_title_v3 import (
                parse_unit_title_request, answer_unit_by_title,
            )
            named_topic = parse_unit_title_request(question)
            if named_topic is not None and named_topic.topic_question:
                return answer_unit_by_title(self, question, named_topic)
        # A fresh, explicitly named word can request several independent
        # facts (meaning, IPA and N sentences in a chosen grade). Handle all
        # facets together before the legacy sentence-anaphora path and the
        # generic model planner. NEVER require an earlier vocabulary batch.
        from .source_word_multifacet_v1 import (
            parse_word_multifacet, answer_word_multifacet,
        )
        word_facet_request = parse_word_multifacet(question)
        if word_facet_request is not None:
            return answer_word_multifacet(self, question, word_facet_request)
        # A coordinated multi-grade request has multiple *independent*
        # quantities: 12 grades x 3 words/grade x 2 sentences/word.
        # Parse it BEFORE unit catalogues, flat intent classifiers and the
        # old sentence batch which wrongly required the two numbers equal.
        from .multigrade_vocab_bundle_v1 import (
            parse_multigrade_vocab_request, answer_multigrade_vocab_request,
        )
        multi = parse_multigrade_vocab_request(question)
        if multi is not None:
            return answer_multigrade_vocab_request(self, question, multi)
        # A single question can request TWO independent facts: how a word
        # is pronounced AND which verified Unit sections contain it.
        # Keep both Wordlist-IPA and Unit-SourceBlock evidence rather than
        # reducing the request to all-text page occurrence counts.
        from .source_word_pronunciation_units_v1 import (
            parse_word_pronunciation_units, answer_word_pronunciation_units,
        )
        word_pron_units = parse_word_pronunciation_units(question)
        if word_pron_units is not None:
            return answer_word_pronunciation_units(self, question, word_pron_units)
        # Unit-contained-word lookup must outrank generic cross-grade
        # comparison. The question may mention twelve grades but asks for
        # verified Unit membership, not word-sense equivalence.
        from .source_unit_keyword_v3 import (
            parse_unit_keyword_request, answer_unit_keyword_request,
        )
        unit_keyword = parse_unit_keyword_request(question)
        if unit_keyword is not None:
            return answer_unit_keyword_request(self, question, unit_keyword)
        # '2 nhóm Unit có tên giống nhau trong 12 lớp' requests TWO
        # normalized TITLE GROUPS, each with >=2 different source grades.
        # The two refers to groups, not Unit ordinals or grade numbers.
        from .source_unit_duplicate_groups_v1 import (
            parse_duplicate_unit_groups, answer_duplicate_unit_groups,
        )
        duplicate_groups = parse_duplicate_unit_groups(question)
        if duplicate_groups is not None:
            return answer_duplicate_unit_groups(self, question, duplicate_groups)
        # 'Tên Unit 7 của 12 lớp' asks for Unit number 7 in EACH grade,
        # not Unit 7 in Grade 12. Check cross-grade title intent before
        # generic grade entity linking and single-Unit fallback routes.
        from .source_multigrade_unit_titles_v3 import (
            parse_multigrade_unit_titles, answer_multigrade_unit_titles,
        )
        titles_request = parse_multigrade_unit_titles(question)
        if titles_request is not None:
            return answer_multigrade_unit_titles(self, question, titles_request)
        # Explicit comparisons across grades query the separately validated
        # evidence index, never an inferred WordSense equivalence. This route
        # is deliberately narrow; ordinary single-grade QA is unchanged.
        from .cross_grade_query_v1 import (
            parse_cross_grade_request, answer_cross_grade,
        )
        cross_grade = parse_cross_grade_request(question)
        if cross_grade is not None:
            return answer_cross_grade(self, question, cross_grade)
        # Random Unit sampling is a distinct operation from listing/counting
        # Units and from sampling exercises. Parse before EntityLinker/Hybrid
        # so "mỗi lớp 3 Unit" cannot be misread as "lớp 3".
        from .source_unit_sampling_v3 import (
            parse_unit_sample_request, answer_unit_sample,
        )
        unit_sample = parse_unit_sample_request(question, self.context)
        if unit_sample is not None:
            return answer_unit_sample(self, question, unit_sample)
        if self.context is not None and self.context.unit_sample_last:
            # An unrelated new question ends this short-lived sampling anchor.
            self.context.unit_sample_last = False
            self.context.unit_sample_count = None
            self.context.unit_sample_per_grade = False
            self.context.unit_sample_grades = []
            self.context.unit_sample_declared_groups = None
        # Cross-grade Unit cardinalities use the verified physical PDF
        # catalogue, NEVER a stale single-grade/one-volume COUNT template.
        # Parse before Hybrid/Qwen so a scope correction like
        # 'tất cả trong 5 lớp' inherits the previous COUNT target.
        from .source_unit_count_v3 import (
            parse_source_unit_count, answer_source_unit_count,
        )
        unit_count = parse_source_unit_count(question, self.context)
        if unit_count is not None:
            return answer_source_unit_count(self, question, unit_count)
        if self.context is not None:
            self.context.unit_count_last = False
        # Resolve explicit PDF page bounds and one Unit example against the
        # actual physical Grade/Volume SourceBlock before generic samplers.
        from .source_explicit_pdf_qa_v3 import (
            parse_exact_pdf_request, answer_exact_pdf_request,
        )
        exact = parse_exact_pdf_request(question)
        if exact is not None:
            sourced = answer_exact_pdf_request(self, question, exact)
            if sourced is not None:
                return sourced
        # A named sentence target must outrank bare quoted Unit-title
        # resolution and the model planner. Specific multi-facet/provenance
        # routes above still take precedence.
        from .source_sentence_batch_v3 import parse_sentence_request, answer_sentence_request
        explicit_sentence = parse_sentence_request(question, self.context)
        if explicit_sentence is not None and (explicit_sentence.mode in ("named", "missing_term") or (explicit_sentence.mode == "invalid" and explicit_sentence.target_word)):
            return answer_sentence_request(self, question, explicit_sentence)
        # Reverse Unit lookup is distinct from explaining a Unit: users may
        # know its printed title but ask which Unit/grade/volume it belongs to.
        # Resolve every matching title from verified Fuseki headings, never
        # a hardcoded title-to-number or a guessed LLM answer.
        from .source_unit_reverse_title_v3 import (
            parse_reverse_unit_title_request, answer_reverse_unit_title,
        )
        reverse_unit = parse_reverse_unit_title_request(question)
        if reverse_unit is not None:
            return answer_reverse_unit_title(self, question, reverse_unit)
        # A verified Unit title is a first-class semantic entity, not an
        # unknown word or an instruction to list ALL Units. Resolve it from
        # actual PDF Unit headings before Qwen3/lexical fallbacks. This also
        # handles 'My pets?' and colloquial Vietnamese 'dạy về cái gì'.
        from .source_unit_title_v3 import (
            parse_unit_title_request, answer_unit_by_title,
        )
        named_unit = parse_unit_title_request(question)
        if named_unit is not None:
            resolved = answer_unit_by_title(self, question, named_unit)
            if resolved.error != "unit_title_not_found" or named_unit.unit_number is not None:
                return resolved
            # The user may be asking about a different, unrelated topic:
            # retain normal NLU if no source title or number was matched.
        from .hybrid_router_v3 import begin_hybrid_turn
        hybrid_answer = begin_hybrid_turn(self, question)
        if hybrid_answer is not None:
            return hybrid_answer
        # Full-size configured planners retain the model-first semantic path.
        # For local Qwen3, prefer validated deterministic source routes
        # first: the tiny model cannot safely plan an arbitrary multi-hop
        # ontology query and should only assist when source NLU cannot decide.
        # This prevents the new model from degrading established KB answers.
        import os
        from .ontology_dynamic_qa import semantic_model_enabled
        model_enabled = (getattr(self, "qwen3_enabled", True) is not False
                         and semantic_model_enabled())
        small_local = (model_enabled and
                       os.getenv("ALPHAMINI_NL2SPARQL_ENGINE", "").lower()
                       == "ollama")
        if model_enabled and not small_local:
            from .semantic_turn_v3 import answer_semantic_turn
            # Other configured provider models are not Qwen3; never label
            # their requests as Qwen3 comparisons in Chat diagnostics.
            return answer_semantic_turn(self, question)
        # Source-backed KB retrieval is authoritative; the tiny model
        # assists only unresolved requests, never inventing final answers.
        # A verified list is a plural source referent: list, meaning, IPA and
        # 'other words' must keep the same 10 headwords (or rotate them).
        # Route it before single-word or opaque ontology planners.
        # Sentence output is a different requested result from sampling words.
        # Route it FIRST, preserving the last verified lexical_batch for
        # follow-ups and supporting vocabulary + examples in one turn.
        from .source_sentence_batch_v3 import (
            parse_sentence_request, answer_sentence_request,
            parse_sentence_preference, answer_sentence_preference,
        )
        preference = parse_sentence_preference(question)
        if preference is not None:
            return answer_sentence_preference(self, question, preference)
        sentence_request = parse_sentence_request(question, self.context)
        if sentence_request is not None:
            return answer_sentence_request(self, question, sentence_request)
        from .vocabulary_sequence_v3 import (
            parse_vocabulary_request, answer_vocabulary_sequence,
        )
        vocab_request = parse_vocabulary_request(question, self.context)
        if vocab_request is not None:
            return answer_vocabulary_sequence(self, question, vocab_request)
        # A pasted search-result locator ("reporter Lớp 5 · Tập 1 · Trang
        # PDF 82") is lexical evidence, not a request to describe a book.
        # Resolve exact headword or guarded Wordlist spelling proposal
        # BEFORE general scoped book/page routing (and before Qwen3).
        from .source_spelling_v3 import parse_scoped_word, answer_scoped_word
        scoped_word = parse_scoped_word(question)
        if scoped_word is not None:
            return answer_scoped_word(self, question, scoped_word)
        # Sampling is a generic KG retrieval operation, not a question/answer
        # fixture. It intentionally accepts cross-grade requests without a
        # page/Unit scope and verifies original SourceBlocks before display.
        from .random_exercises_v3 import parse_sample_request, answer_random_exercises
        sample = parse_sample_request(question)
        if sample is not None:
            return answer_random_exercises(self, question, sample)
        # Reverse provenance is a generic ontology SourceBlock lookup, not
        # lexical translation. It must run before both ordinary rule NLU and
        # optional LLM planners, which otherwise misread a quoted sentence as
        # an anaphoric single-word dictionary request.
        from .source_reverse_provenance_v3 import (
            parse_reverse_source_request, answer_reverse_source,
        )
        reverse = parse_reverse_source_request(question)
        if reverse is not None:
            return answer_reverse_source(self, question, reverse)
        # This fallback is intentionally narrow; unrestricted utterances are
        # handled by the semantic planner above when it is configured.
        from .question_understanding_v3 import analyze_question
        previous = self.context.lexical_term if self.context else None
        understanding = analyze_question(
            question, previous_lexical_term=previous,
        )
        result = self._ask_understanding(question, understanding)
        if (small_local and getattr(self, "analysis_mode", None) is None and
                (understanding.issue or
                 result.intent.intent == "CLARIFICATION_NEEDED")):
            # The small model supplies typed intent/slot suggestions only.
            # If it cannot produce a valid grounded answer, preserve the
            # ordinary clarification instead of breaking the old workflow.
            from .semantic_turn_v3 import answer_semantic_turn
            self.qwen3_called = True
            suggested = answer_semantic_turn(self, question)
            if suggested.error is None:
                return suggested

        # A referent is remembered ONLY after successful source-backed QA.
        # Explicit new headwords replace old ones; failed lookups do not
        # promote an unverified user-supplied term as conversational truth.
        if self.context is not None:
            if (understanding.lexical and not understanding.issue and
                    understanding.route == "source_reverse_glossary"):
                # Inverse queries supply an IPA/gloss, NOT a headword.
                # Only a single supported distinct headword may become the
                # referent of 'nó', 'từ này' in the following user turn.
                unique = {row.get("headword") for row in result.rows
                          if row.get("headword")}
                if result.error is None and len(unique) == 1 and result.graphs:
                    self.context.lexical_term = next(iter(unique))
                    grades = {int(row["grade"]) for row in result.rows}
                    volumes = {int(row["volume"]) for row in result.rows}
                    self.context.lexical_grade = next(iter(grades)) if len(grades) == 1 else None
                    self.context.lexical_volume = next(iter(volumes)) if len(volumes) == 1 else None
                else:
                    self.context.lexical_term = None
                    self.context.lexical_grade = None
                    self.context.lexical_volume = None
            elif understanding.lexical and not understanding.issue:
                if result.error is None and result.rows and result.graphs:
                    self.context.lexical_term = understanding.lexical.term
                    if not understanding.contextual:
                        self.context.lexical_grade = (
                            understanding.entities.grades[0]
                            if len(understanding.entities.grades) == 1 else None
                        )
                        self.context.lexical_volume = (
                            understanding.entities.volumes[0]
                            if len(understanding.entities.volumes) == 1 else None
                        )
                    else:
                        if len(understanding.entities.grades) == 1:
                            self.context.lexical_grade = understanding.entities.grades[0]
                        if len(understanding.entities.volumes) == 1:
                            self.context.lexical_volume = understanding.entities.volumes[0]
                elif not understanding.contextual:
                    self.context.lexical_term = None
                    self.context.lexical_grade = None
                    self.context.lexical_volume = None
            elif understanding.issue == "multiple_headwords" or (
                not understanding.issue and result.error is None
            ):
                # A successful shift to another topic invalidates the
                # short-follow-up anchor rather than leaking stale words.
                self.context.lexical_term = None
                self.context.lexical_grade = None
                self.context.lexical_volume = None
        return result

    def _ask_understanding(self, question, understanding) -> QAResult:
        lexical = understanding.lexical
        if understanding.issue:
            return QAResult(
                question=question,
                intent=IntentDecision("CLARIFICATION_NEEDED", 1.0,
                                      understanding.issue, action="clarify"),
                entities=understanding.entities,
                planned=None, sparql_query=None, rows=[],
                answer_text=understanding.clarification or
                            "Hãy nêu rõ loại nội dung hoặc mục từ cần tra.",
                error=understanding.issue, context=self.context,
            )
        if lexical is None:
            intent = understanding.intent
            entities = understanding.entities
            if understanding.route == "source_unit_count":
                from .source_unit_count_v3 import (
                    parse_source_unit_count, answer_source_unit_count,
                )
                unit_req = parse_source_unit_count(question, self.context)
                if unit_req is not None:
                    return answer_source_unit_count(self, question, unit_req)
            # The TongHop catalogue currently covers only one volume in some
            # grades. Complete Unit lists must use ALL verified source PDFs,
            # with source-checked section boundaries and actual titles.
            if intent.intent == "LIST_UNITS":
                from .source_unit_catalogue_v3 import answer_source_unit_catalogue
                return answer_source_unit_catalogue(
                    self, question, entities=entities, intent=intent,
                )
            # Routing is decided once by shared NLU before SPARQL planning.
            if understanding.route == "semantic_evidence":
                from .source_semantic_qa_v3 import answer_semantic_evidence
                return answer_semantic_evidence(
                    self, question, entities=entities, intent=intent,
                )
            if understanding.route == "source_typed_count":
                from .source_typed_count_v3 import source_typed_count
                return source_typed_count(
                    self, question, entities=entities, intent=intent,
                )
            # Multi-grade dialogue requests require one verified exchange
            # per grade; a sentence-pattern listing cannot satisfy them.
            if understanding.route == "source_dialogue_listing":
                from .source_dialogue_v3 import source_dialogue_listing
                return source_dialogue_listing(
                    self, question, entities=entities, intent=intent,
                )
            # Prevent list-vs-word-vs-page handlers from competing.
            if understanding.route == "source_typed_listing":
                from .source_typed_listing_v3 import source_typed_listing
                return source_typed_listing(
                    self, question, entities=entities, intent=intent,
                )
            if understanding.route == "source_coursework":
                from .source_coursework_v3 import answer_source_coursework
                return answer_source_coursework(
                    self, question, entities=entities, intent=intent,
                )
            if understanding.route == "source_page_exercises":
                from .source_coursework_v3 import answer_source_coursework
                return answer_source_coursework(
                    self, question, entities=entities, intent=intent,
                )
            if (understanding.route == "page_content" and
                    intent.intent in ("GET_GRAMMAR", "GET_SENTENCE", "GET_TOPIC")):
                from .source_content_v3 import source_typed_page_content
                return source_typed_page_content(
                    self, question, entities=entities, intent=intent,
                )
            if intent.intent == "GET_UNIT_INFO":
                from .source_unit_title_v3 import _error_result
                return _error_result(self,question,entities,
                    "Chưa xác định được một Unit cụ thể để truy xuất. Hãy nêu số Unit, lớp và tập sách nếu cần.",
                    "unit_scope_clarification_required")
            return super().ask(question)

        if understanding.route == "source_reverse_glossary":
            from .source_reverse_glossary_v3 import answer_reverse_glossary
            return answer_reverse_glossary(
                self, question, lexical=lexical,
                entities=understanding.entities, intent=understanding.intent,
            )

        if lexical.intent in (
            "GET_WORD_ENTRY", "GET_WORD_MEANING",
            "GET_WORD_PRONUNCIATION", "GET_WORD_USAGE",
        ):
            from .source_glossary_v3 import answer_word_entry
            intent = understanding.intent
            entities = understanding.entities
            if understanding.contextual and self.context:
                if not entities.grades and self.context.lexical_grade is not None:
                    entities.grades = [self.context.lexical_grade]
                if not entities.volumes and self.context.lexical_volume is not None:
                    entities.volumes = [self.context.lexical_volume]
            if lexical.intent == "GET_WORD_USAGE":
                from .source_usage_examples_v3 import answer_word_usage
                return answer_word_usage(
                    self, question, term=lexical.term,
                    intent=intent, entities=entities,
                )
            return answer_word_entry(
                self, question, term=lexical.term, intent=intent, entities=entities,
            )

        term = lexical.term
        idx = self._graph_index()
        request_entities = understanding.entities
        if understanding.contextual and self.context:
            if not request_entities.grades and self.context.lexical_grade is not None:
                request_entities.grades = [self.context.lexical_grade]
            if not request_entities.volumes and self.context.lexical_volume is not None:
                request_entities.volumes = [self.context.lexical_volume]
        grade_filter = set(request_entities.grades)
        volume_filter = set(request_entities.volumes)
        if len(grade_filter) == 2 and re.search(r"(?:đến|tới|to|through)\s+(?:lớp\s*|grade\s*)?(?:1[0-2]|[1-9])", question, re.I):
            lower, upper = sorted(grade_filter)
            grade_filter = set(range(lower, upper + 1))
        selected_graphs = [g for g in idx.dataset_graphs
                           if idx.dataset_books.get(g)
                           and (not grade_filter or idx.dataset_books[g][0].grade in grade_filter)
                           and (not volume_filter or idx.dataset_books[g][0].volume in volume_filter)]
        sparql = _sparql_for_term(term, selected_graphs)
        result = self.fuseki.query(sparql)
        records = self._bindings_to_rows(result.get("results", {}).get("bindings", []))
        # Regex boundary on retrieved FULL source text, not substring matching.
        pattern = re.compile(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", re.IGNORECASE)
        graph_to_book = {
            graph: books[0]
            for graph, books in idx.dataset_books.items()
            if books
        }
        rows = []
        for row in records:
            text = row.get("label", "")
            hit_count = len(pattern.findall(text))
            if hit_count == 0:
                continue
            book = graph_to_book.get(row.get("g", ""))
            if book is None:
                continue
            rows.append({
                "form": term,
                "grade": str(book.grade),
                "volume": str(book.volume),
                "page": str(row.get("pageNum", "")),
                "text": text,
                "source_block_id": str(row.get("blockId", "")),
                "count": str(hit_count),
                "graph": row.get("g", ""),
            })

        occurrences = sum(int(r["count"]) for r in rows)
        by_book = Counter((r["grade"], r["volume"]) for r in rows)
        # 'Where is word X mentioned?' is not a Word Sense question.
        # Answer the requested PDF page locations instead of inventing a
        # statement on meaning, with exact source-block provenance retained.
        if lexical.intent == "FIND_WORD_OCCURRENCES":
            locations = {}
            for r in rows:
                locations.setdefault((int(r["grade"]), int(r["volume"])), set()).add(int(r["page"]))
            lines = [f"Tra cứu từ “{term}” trên {len(selected_graphs)} tập sách Global Success.",
                     f"Tìm thấy {occurrences} lần xuất hiện trong {len(rows)} block nguồn."
                     if rows else "Không tìm thấy dạng từ này trong các block nguồn của phạm vi đã chọn."]
            for (grade, volume), pages in sorted(locations.items()):
                lines.append(f"- Lớp {grade}, tập {volume}: trang "
                             + ", ".join(map(str, sorted(pages)))
                             + f" ({sum(1 for r in rows if int(r['grade'])==grade and int(r['volume'])==volume)} block).")
            if rows:
                lines.append("Dẫn chứng nguyên văn (lớp/tập/trang/ID block):")
                for r in rows[:8]:
                    snippet = " ".join(r["text"].split())
                    lines.append(f"- {r['grade']}/{r['volume']}, trang {r['page']}, "
                                 f"{r['source_block_id']}: {snippet[:160]}")
                lines.append("Lưu ý: kết quả tìm trên toàn văn SourceBlock, có thể gồm mục lục/Book map và văn bản OCR; "
                             "đây là vị trí xuất hiện của mặt chữ, không phải dữ liệu Word Sense đã duyệt.")
            if len(records) == 1000:
                lines.append("⚠ Giới hạn 1000 block: danh sách có thể chưa đầy đủ.")
            decision = IntentDecision("FIND_WORD_OCCURRENCES", 0.94,
                                      "lexical source occurrence lookup", action="lookup", content_type="vocabulary")
            return QAResult(question=question, intent=decision, entities=request_entities,
                            planned=None, sparql_query=sparql, rows=rows,
                            answer_text="\n".join(lines), error=None,
                            raw_bindings=result.get("results", {}).get("bindings", []),
                            graphs=list(selected_graphs), context=self.context)
        lines = [
            f"Tra cứu dạng từ “{term}” trên {len(idx.dataset_graphs)} nguồn sách.",
            f"Tìm được {occurrences} lần xuất hiện trong {len(rows)} block nguồn "
            f"thuộc {len(by_book)} tập sách." if rows else
            "Không tìm thấy lần xuất hiện đúng dạng từ này trong các block nguồn đã nạp.",
        ]
        for (grade, volume), count in sorted(by_book.items()):
            lines.append(f"- Lớp {grade}, tập {volume}: {count} block có dẫn nguồn.")
        if rows:
            lines.append("Một số ngữ cảnh nguyên văn (có thể chứa lỗi OCR):")
            for r in rows[:20]:
                sample = " ".join(r["text"].split())
                if len(sample) > 220:
                    sample = sample[:217] + "..."
                lines.append(
                    f"- Lớp {r['grade']} tập {r['volume']}, trang {r['page']}, "
                    f"block {r['source_block_id']}: {sample}"
                )
            if len(rows) > 20:
                lines.append(
                    f"Còn {len(rows)-20} block xuất hiện khác trong dữ liệu truy vấn."
                )
        lines.append(
            "Kết luận về Word Sense: CHƯA THỂ XÁC NHẬN mọi lần xuất hiện "
            "có cùng một nghĩa. Giống mặt chữ không đủ để gộp nghĩa; "
            "cần nhãn POS, Word Sense và đối chiếu ngữ cảnh đã kiểm duyệt."
        )
        if len(records) == 1000:
            lines.append("Cảnh báo: truy vấn đạt giới hạn 1000 block; chưa xác nhận đầy đủ hơn.")
        decision = IntentDecision(
            "COMPARE_WORD_SENSE", 0.95, "cross-book source-backed sense comparison",
            action="compare", content_type="vocabulary",
        )
        return QAResult(
            question=question,
            intent=decision,
            entities=link_entities(question),
            planned=None,
            sparql_query=sparql,
            rows=rows,
            answer_text="\n".join(lines),
            error=None,
            raw_bindings=result.get("results", {}).get("bindings", []),
            graphs=list(selected_graphs),
            context=self.context,
        )
