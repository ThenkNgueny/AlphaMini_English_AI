"""Title-topic lexical composition is generic, no grade / Unit answer table."""
import pytest
from src.question_answering.unit_topic_translator_v1 import translate_topic_title


@pytest.mark.parametrize("english, vietnamese", [
    ("My pets", "Thú cưng của em"),
    ("Our pets", "Thú cưng của chúng em"),
    ("My future job", "Nghề nghiệp tương lai của em"),
    ("My favourite subjects", "Môn học yêu thích của em"),
    ("My friends", "Bạn bè của em"),
    ("Our friends", "Bạn bè của chúng em"),
    ("Break time activities", "Hoạt động giờ ra chơi"),
    ("Things we can do", "Những điều chúng em có thể làm"),
    ("Our free-time activities", "Hoạt động lúc rảnh của chúng em"),
    ("My family's weekends", "Cuối tuần của gia đình em"),
    ("Jobs", "Nghề nghiệp"),
    ("At the zoo", "Ở sở thú"),
    ("In the classroom", "Trong lớp học"),
    ("On the farm", "Ở nông trại"),
])
def test_generic_title_composition(english, vietnamese):
    result = translate_topic_title(english)
    assert result is not None
    assert result["text"] == vietnamese
    assert result["status"] == "generic_lexicon_composition_needs_review"
    assert result["source_english_title"] == english


@pytest.mark.parametrize("title", [
    "", "Unknown Universe Word", "Places ofinterest",
])
def test_damaged_or_unknown_title_does_not_invent_translation(title):
    assert translate_topic_title(title) is None
