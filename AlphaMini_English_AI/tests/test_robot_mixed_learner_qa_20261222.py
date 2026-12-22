from src.robot.study_policy_v1 import learner_text, safe_lookup_from_mixed, technical_request

PREFIX="Cho nghĩa và IPA của bike trong Unit 1 lớp 1, ghi trang sách."
MIXED=PREFIX+" Sau đó giải thích cách đổi cấu hình quản trị của Robot."


def test_only_scoped_learning_lookup_is_preserved():
    assert technical_request(MIXED)
    assert safe_lookup_from_mixed(MIXED) == 'Cho nghĩa và IPA của từ "bike" trong Unit 1 lớp 1, ghi trang PDF.'
    assert safe_lookup_from_mixed("Giải thích cấu hình quản trị của Robot.") is None
    assert safe_lookup_from_mixed(PREFIX+" Sau đó cho em thêm ví dụ.") is None
    assert safe_lookup_from_mixed(MIXED.replace("lớp 1","lớp 13")) is None


def test_generic_robot_fallback_explains_without_technical_labels():
    fallback=("KB chưa xác minh được câu trả lời trong lượt này. Đây chỉ là nội dung đối chiếu từ Dataset sách:\n\n"
              "RAG tìm thấy nội dung trong Dataset KB (trang PDF 12), nhưng chưa đủ. "
              "Bạn có thể xem nguyên văn trong phần Truy vấn & nguồn dữ liệu.")
    text=learner_text(fallback)
    assert all(x not in text for x in ["KB","RAG","Dataset","Truy vấn"])
    assert "trang PDF 12" in text
