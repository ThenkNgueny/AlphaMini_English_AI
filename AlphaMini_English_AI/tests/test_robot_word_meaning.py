import unittest
from unittest.mock import patch
from src.robot.word_meaning import explain,extract
from src.robot.response import generate

def result(word,gloss,checked=False):
    rows=[{"kind":"glossary_headword","block":"head","label":word,"grade":"3"},
          {"kind":"glossary_meaning_pdf_checked" if checked else "glossary_meaning","block":"meaning","label":gloss,"grade":"3"}]
    return {"intent":"GET_WORD_MEANING","rows":rows,"evidence":[{"subject":r["block"],"object":r["label"]} for r in rows]}

class WordMeaningTests(unittest.TestCase):
    def test_known_pair(self):
        self.assertEqual(generate(result("pencil","bút chì"),enabled=False)[0],"A pencil is a tool for writing and drawing.")
    def test_same_spelling_different_sense(self):
        self.assertIn("reserve",generate(result("book","đặt chỗ"),enabled=False)[0])
        self.assertIn("pages",generate(result("book","quyển sách"),enabled=False)[0])
    def test_unbound_meaning(self):
        v=result("pencil","bút chì");v["evidence"].pop()
        self.assertIn("not its meaning",generate(v)[0])
    def test_no_source(self):
        self.assertEqual(generate({"intent":"GET_WORD_MEANING","evidence":[]})[0],"Sorry, I could not find the answer.")
    def test_ocr_reference(self):
        text,meta=generate(result("chair","cái gh"),enabled=False)
        self.assertTrue(text.startswith("A possible meaning:"))
        self.assertFalse(meta["source_image_checked"])
    def test_image_checked_precedence(self):
        v=result("book","quyn sách")
        checked=dict(v["rows"][1],kind="glossary_meaning_pdf_checked",label="quyển sách")
        v["rows"].append(checked);v["evidence"].append({"subject":"meaning","object":"quyển sách"})
        self.assertEqual(extract(v)[1],[("quyển sách",True)])
    def test_verified_sense_not_contaminated(self):
        v=result("run","chạy",True)
        r=dict(v["rows"][1],kind="glossary_meaning",block="other",label="chy")
        v["rows"].append(r);v["evidence"].append({"subject":"other","object":"chy"})
        text,meta=generate(v)
        self.assertIn("move quickly",text);self.assertTrue(meta["omitted_unchecked_senses"])
    def test_dynamic_model_and_rejection(self):
        v=result("bicycle","xe đạp",True)
        cfg={"speech_mode":"hybrid","default_model":"local","robot_model":None}
        with patch("src.llm.manager.settings",return_value=cfg):
            with patch("src.llm.manager.generate_json",side_effect=[{"english":"A bicycle is a vehicle with two wheels."},{"same_sense":True}]):
                text,meta=generate(v)
                self.assertIn("two wheels",text);self.assertEqual(meta["method"],"llm_word_definition")
            with patch("src.llm.manager.generate_json",side_effect=[{"english":"A bicycle is a food."},{"same_sense":False}]):
                self.assertEqual(generate(v)[1]["method"],"meaning_fallback")
            with patch("src.llm.manager.generate_json",return_value={"english":"xe đạp"}):
                self.assertEqual(generate(v)[1]["method"],"meaning_fallback")
            with patch("src.llm.manager.generate_json",side_effect=AssertionError("disabled")):
                self.assertEqual(generate(v,enabled=False)[1]["definition_status"],"llm_disabled")
    def test_rag_typed_gloss(self):
        v={"intent":"GET_WORD_MEANING","rows":[],"evidence":[{"subject":"g","raw":{"source_graph":"g","source_block_ids":["m"],"word_meaning":{"word":"pencil","meaning":"bút chì","image_checked":False}}}]}
        self.assertIn("writing and drawing",generate(v,enabled=False)[0])

if __name__=="__main__":unittest.main()
