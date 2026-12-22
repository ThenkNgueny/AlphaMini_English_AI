"""Source-anchored grammar TEACHING notes, never fake printed textbook formulas.

A verified printed Grammar outline licenses *which* topic to teach. The
definitions, patterns and worked examples below are general pedagogical
explanations authored by this project, NOT copied/attributed as PDF sentences.
Source citation stays on the exact original heading blocks. No RDF writes.
"""
from __future__ import annotations
import re
import unicodedata

# id, match signals in compact OCR title, Vietnamese name, simple description,
# pattern, usage and pedagogical example. Never claim the example is printed.
TOPICS = (
 ("must_prohibition",("modalverbmustmustnt",),"Must và mustn't",
  "Must diễn tả điều bắt buộc; mustn't diễn tả điều bị cấm.",
  "S + must/mustn't + V (nguyên mẫu).",
  "Mustn't là không được làm, khác với don't have to là không bắt buộc làm.",
  "You must stay on the path. You mustn't feed the animals."),
 ("concession_connectors",("connectorsalthoughthoughandhowever",),"Liên từ although/though và từ nối however",
  "Although và though mở đầu mệnh đề nhượng bộ; however nối ý tương phản giữa các câu.",
  "Although/Though + S + V, S + V. / S + V. However, S + V.",
  "Không thêm but ở mệnh đề chính sau although/though; however cần dấu câu thích hợp.",
  "Although the film was long, I enjoyed it. / The film was long. However, I enjoyed it."),
 ("comparative_adverbs",("comparativeformsofadverbs","comparativeadverbs"),"So sánh hơn của trạng từ",
  "So sánh cách thức hoặc mức độ thực hiện hành động, không phải đặc điểm của sự vật.",
  "V + trạng từ ngắn + -er + than (harder, faster); V + more + trạng từ dài + than (more carefully).",
  "Một số dạng bất quy tắc: well → better, badly → worse; early → earlier.",
  "Mai drives more carefully than I do. Nam runs faster than I do."),
 ("future_timetable",("presentsimpleforfutureevents",),"Hiện tại đơn chỉ lịch tương lai",
  "Dùng thì hiện tại đơn để nói về giờ khởi hành, lịch học hoặc sự kiện có thời gian ấn định.",
  "S + V(s/es) + mốc thời gian tương lai.",
  "Dựa vào lịch trình đã công bố, không dùng cách này chỉ vì sự kiện tình cờ xảy ra ở tương lai.",
  "The train leaves at seven tomorrow morning."),
 ("first_conditional_modals",("modalverbsinfirstconditionalsentences",),"Modal trong mệnh đề kết quả của điều kiện loại 1",
  "Với điều kiện có thể xảy ra trong tương lai, modal ở vế kết quả có thể diễn tả khả năng, lời khuyên hoặc nghĩa vụ.",
  "If + S + V(s/es), S + can/may/might/should/must + V.",
  "Can diễn tả khả năng, may/might diễn tả khả năng xảy ra, should là lời khuyên, must là điều bắt buộc. Không mặc định vế kết quả phải dùng will.",
  "If we finish early, we might catch the bus. If you feel tired, you should rest."),
 ("obligation_advice",("modalverbsmusthavetoandshould",),"Must, have to và should",
  "Must và have to diễn tả yêu cầu hoặc nghĩa vụ; should để đưa lời khuyên.",
  "S + must/should + V; S + have/has to + V.",
  "Have to thường chỉ quy định hoặc hoàn cảnh bên ngoài; must có thể là yêu cầu mạnh. Mustn't là cấm; don't have to là không cần.",
  "You must tell the truth. We have to wear a uniform. You should get some rest."),
 ("manner_result_clauses",("adverbialclausesofmannerandresult",),"Mệnh đề trạng ngữ chỉ cách thức và kết quả",
  "Mệnh đề chỉ cách thức cho biết việc diễn ra như thế nào; mệnh đề chỉ kết quả cho biết hệ quả phát sinh.",
  "Cách thức: S + V + as/as if/as though + mệnh đề. Kết quả: so + tính từ/trạng từ + that + mệnh đề; such + cụm danh từ + that + mệnh đề.",
  "As if và as though nghĩa là như thể; so ... that và such ... that diễn tả kết quả, không đồng nhất với so that chỉ mục đích.",
  "He spoke as if he knew me. The room was so noisy that we couldn't hear the teacher."),
 ("condition_comparison_clauses",("adverbialclausesofconditionandcomparison",),"Mệnh đề trạng ngữ chỉ điều kiện và so sánh",
  "Mệnh đề điều kiện nêu điều kiện của sự việc; mệnh đề so sánh đối chiếu mức độ hoặc cách thức.",
  "Điều kiện: if/unless/as long as + mệnh đề. So sánh: as … as + mệnh đề hoặc comparative + than + mệnh đề.",
  "Unless thường có nghĩa if ... not; không thêm phủ định máy móc. Phân biệt as long as chỉ điều kiện và cặp as … as để so sánh ngang bằng.",
  "You can join us if you finish on time. She speaks as clearly as her teacher does."),
 ("reporting_requests_offers_advice",("reportedspeechreportingordersrequestsoffersandadvice",),"Tường thuật mệnh lệnh, yêu cầu, đề nghị và lời khuyên",
  "Chọn động từ tường thuật tương ứng; không dùng cùng một cấu trúc cho mọi loại lời nói.",
  "Ra lệnh: told + O + to V; yêu cầu: asked + O + to V; ngỏ ý làm giúp: offered to + V; khuyên: advised + O + to V.",
  "Với mệnh lệnh hay yêu cầu phủ định, dùng O + not to V. Sau offered to, chính người đưa lời đề nghị thực hiện hành động.",
  "She asked me to wait. He offered to carry my bag. The doctor advised us to rest."),
 ("should_advice",("shouldnt","shouldforadvice"),"Lời khuyên với should và shouldn't",
  "Dùng should để khuyên nên làm và shouldn't để khuyên không nên làm.",
  "S + should/shouldn't + V (nguyên mẫu).",
  "Không thêm to sau should; không dùng để diễn tả một mệnh lệnh bắt buộc.",
  "You should rest. You shouldn't stay up late."),
 ("same_different",("likedifferentfrom","differentfromnotasas"),"So sánh với like, different from và (not) as … as",
  "Dùng để nói hai sự vật tương tự, khác nhau hoặc có mức độ bằng nhau/không bằng nhau.",
  "be like + N; be different from + N; (not) as + tính từ/trạng từ + as.",
  "Giữ nguyên dạng tính từ hoặc trạng từ ở giữa hai từ as.",
  "This picture isn't as colourful as that one."),
 ("wh_to_infinitive",("questionwordsbeforetoinfinitive",),"Từ để hỏi + to-infinitive",
  "Dùng sau những động từ như know, decide, show, ask để nói về điều cần làm.",
  "what/where/when/how + to + V.",
  "Đây không phải câu hỏi trực tiếp: What should I do? → I don't know what to do.",
  "Can you show me how to use this app?"),
 ("perfect_gerund",("perfectgerunds",),"Danh động từ hoàn thành",
  "Dạng danh động từ nhấn mạnh hành động đã xảy ra trước hành động khác.",
  "having + V3/ed; phủ định: not having + V3/ed.",
  "Có thể theo sau giới từ hoặc một số động từ; phân biệt với phân từ hoàn thành dùng để rút gọn mệnh đề.",
  "She apologised for having arrived late."),
 ("sentential_which",("relativeclausesreferringtoawholesentence",),"Which thay cho cả mệnh đề trước",
  "Which có thể bình luận về toàn bộ sự việc vừa nêu, không chỉ danh từ đứng gần nhất.",
  "Mệnh đề chính, which + động từ/phần bổ sung.",
  "Có dấu phẩy trước which; không dùng that thay cho which ở cấu trúc này.",
  "The train was delayed, which made us late."),
 ("quantifiers",("somealotoflotsof",),"Lượng từ some, a lot of, lots of",
  "Dùng để nói một lượng hoặc số lượng chưa xác định.",
  "some + danh từ đếm được số nhiều hoặc không đếm được; a lot of / lots of + danh từ số nhiều hoặc không đếm được.",
  "some thường gặp trong câu khẳng định; a lot of và lots of diễn đạt số lượng nhiều.",
  "We have some books and lots of time."),
 ("recommendations",("suggestadviserecommend","v-ingaclausewithshould"),"Đưa ra lời khuyên với suggest, advise, recommend",
  "Dùng các động từ khuyên hoặc đề xuất một hành động.",
  "suggest/recommend + V-ing; suggest (that) + S + (should) + V; advise + O + to V.",
  "Không mặc định ba động từ có thể dùng cùng một cấu trúc ở mọi ngữ cảnh.",
  "I suggest taking a break. — Tôi đề nghị nghỉ giải lao."),
 ("infinitive_clauses",("toinfinitiveclauses",),"Mệnh đề nguyên mẫu với to",
  "Dùng một cụm to + V để nêu mục đích, ý định hoặc thông tin bổ sung.",
  "to + V (+ object/complement).",
  "Cấu trúc và vị trí thay đổi theo chức năng trong câu.",
  "She went to the library to study."),

 ("compound_sentences",("compoundsentences","conjunctionsincompoundsentences","simpleandcompoundsentences","simplecompoundandcomplexsentences"),"Câu ghép (Compound sentences)",
  "Câu gồm ít nhất hai mệnh đề độc lập. Mỗi mệnh đề có chủ ngữ và động từ, có thể đứng riêng thành câu.",
  "S + V, and/but/so + S + V.","and: bổ sung; but: đối lập; so: kết quả. Không nhầm câu ghép với câu có hai động từ chung chủ ngữ.",
  "I like music, but my brother likes sports. — Tôi thích âm nhạc nhưng em trai tôi thích thể thao."),
 ("simple_sentences",("simplesentences","simplecompoundandcomplexsentences"),"Câu đơn (Simple sentences)",
  "Câu có một mệnh đề độc lập, diễn đạt một ý trọn vẹn.",
  "S + V (+ O/C).","Có thể có nhiều thành phần nhưng chỉ một mệnh đề độc lập.",
  "Lan watches TV. — Lan xem ti vi."),
 ("complex_sentences",("complexsentences","simplecompoundandcomplexsentences"),"Câu phức (Complex sentences)",
  "Câu có một mệnh đề chính và ít nhất một mệnh đề phụ thuộc.",
  "Main clause + because/although/when/if + subordinate clause.","Mệnh đề phụ diễn đạt lý do, thời gian, điều kiện hoặc tương phản.",
  "I stayed home because it rained. — Tôi ở nhà vì trời mưa."),
 ("wh_questions",("whquestionwords","yesnoandwhquestions","whquestions"),"Câu hỏi với từ để hỏi (Wh-questions)",
  "Dùng what, where, when, who, why, how để hỏi thông tin cụ thể.",
  "Wh-word + trợ động từ + S + V...?","Nếu từ để hỏi là chủ ngữ, thường không dùng do/does/did: Who called you?",
  "Why do you like this programme? — Vì sao bạn thích chương trình này?"),
 ("yes_no_questions",("yesnoquestions","yesnoandwhquestions"),"Câu hỏi Yes/No",
  "Câu hỏi có câu trả lời cơ bản là Yes hoặc No.",
  "Do/Does/Did + S + V...?; Be + S + ...?","Chọn trợ động từ theo thì và chủ ngữ.",
  "Do you play chess? — Yes, I do."),
 ("present_simple",("presentsimple",),"Thì hiện tại đơn",
  "Diễn tả thói quen, sự thật hoặc lịch trình.",
  "S + V(s/es); S + do/does not + V; Do/Does + S + V?","Với he/she/it, động từ thường thêm -s/-es.",
  "She reads every day. — Cô ấy đọc sách mỗi ngày."),
 ("present_continuous",("presentcontinuous",),"Thì hiện tại tiếp diễn",
  "Diễn tả việc đang xảy ra hoặc kế hoạch đã sắp xếp.",
  "S + am/is/are + V-ing.","Dùng am/is/are phù hợp với chủ ngữ.",
  "They are studying now. — Họ đang học."),
 ("present_perfect",("presentperfect",),"Thì hiện tại hoàn thành",
  "Diễn tả trải nghiệm hoặc hành động quá khứ có liên hệ với hiện tại.",
  "S + have/has + V3/ed.","Thường gặp ever, never, already, yet, since, for.",
  "I have visited Hue. — Tôi đã từng đến Huế."),
 ("past_simple",("pastsimple",),"Thì quá khứ đơn",
  "Diễn tả hành động đã xảy ra và kết thúc trong quá khứ.",
  "S + V2/ed; S + did not + V; Did + S + V?","Thường gặp yesterday, last week, ago.",
  "We visited the museum yesterday. — Hôm qua chúng tôi đã thăm bảo tàng."),
 ("past_continuous",("pastcontinuous",),"Thì quá khứ tiếp diễn",
  "Diễn tả hành động đang diễn ra tại một thời điểm trong quá khứ.",
  "S + was/were + V-ing.","Kết hợp when/while để diễn tả các hành động giao nhau.",
  "I was reading when she called. — Tôi đang đọc thì cô ấy gọi."),
 ("future_simple",("futuresimple","futurewithwill"),"Thì tương lai đơn",
  "Diễn tả dự đoán hoặc quyết định tại thời điểm nói.",
  "S + will + V.","Thường dùng với dự đoán hoặc lời hứa.",
  "I will call you tomorrow. — Ngày mai tôi sẽ gọi bạn."),
 ("going_to",("begoingto",),"Tương lai với be going to",
  "Nói về dự định hoặc dự đoán dựa trên dấu hiệu hiện tại.",
  "S + am/is/are going to + V.","Dùng khi đã có dự định từ trước.",
  "We are going to visit Da Nang. — Chúng tôi định đến Đà Nẵng."),
 ("articles",("articles","zeroarticle"),"Mạo từ a, an, the và không dùng mạo từ",
  "a/an dùng khi giới thiệu danh từ đếm được số ít chưa xác định; the dùng khi người nghe biết đối tượng.",
  "a + phụ âm đầu về âm; an + nguyên âm đầu về âm; the + danh từ xác định.","Có danh từ dùng không có mạo từ tùy ngữ cảnh.",
  "She has a cat. The cat is black."),
 ("adverbs_frequency",("adverbsoffrequency",),"Trạng từ chỉ tần suất",
  "Diễn tả mức độ thường xuyên của hành động.",
  "S + often/usually/sometimes + V; S + be + always/often + ...","Thường đứng trước động từ thường nhưng sau động từ be.",
  "He often goes swimming."),
 ("comparative",("comparativeadjectives","comparativeformsofadjectives","comparativeandsuperlative","superlativeadjectives"),"So sánh hơn và so sánh nhất",
  "Dùng tính từ hoặc trạng từ để so sánh hai hoặc nhiều đối tượng.",
  "short adj + -er than; more + long adj + than; the + -est/most + adj.","Chú ý dạng bất quy tắc như good → better → best.",
  "This book is more interesting than that one."),
 ("double_comparatives",("doublecomparative",),"So sánh kép",
  "Diễn tả hai thay đổi đồng thời hoặc mức độ thay đổi tăng dần.",
  "The + comparative ..., the + comparative ...","Hai vế diễn tả quan hệ thay đổi.",
  "The more you practise, the better you become."),
 ("conditional",("conditional","type1andtype2","firstconditional"),"Câu điều kiện",
  "Nêu điều kiện và kết quả có thể xảy ra, tùy loại câu.",
  "Type 1: If + S + V(s/es), S + will + V; Type 2: If + S + V2/ed, S + would + V.","Loại 1 nói về khả năng có thật; loại 2 nói về tình huống giả định.",
  "If it rains, we will stay home."),
 ("relative_clauses",("relativeclauses","relativepronouns","relativclauses"),"Mệnh đề quan hệ",
  "Bổ sung hoặc xác định thông tin cho danh từ bằng who, which, that, whose.",
  "Noun + who/which/that + clause.","Mệnh đề không xác định dùng dấu phẩy và không bỏ đại từ quan hệ.",
  "The girl who lives next door is my friend."),
 ("nondefining_relative",("nondefiningrelativeclauses",),"Mệnh đề quan hệ không xác định",
  "Bổ sung thông tin không thiết yếu và có dấu phẩy.",
  "Noun, who/which + clause, ...","Không dùng that trong mệnh đề không xác định.",
  "Hanoi, which is the capital of Viet Nam, is a large city."),
 ("passive",("passivevoice","activeandpassivevoice"),"Câu bị động",
  "Nhấn mạnh người hoặc vật chịu tác động của hành động.",
  "S + be (chia theo thì) + V3/ed (+ by + agent).","Với modal: S + modal + be + V3/ed.",
  "The room is cleaned every day."),
 ("reported_speech",("reportedspeech","reportingorders","reportingquestions"),"Câu tường thuật",
  "Thuật lại lời nói của người khác mà không trích dẫn trực tiếp.",
  "S + said (that) + clause; S + asked + if/whether/wh-word + clause.","Chú ý đổi đại từ, thời gian và thì khi cần.",
  "She said that she was tired."),
 ("modals",("modalverbs","modalverb","mightforfuturepossibility"),"Động từ khuyết thiếu",
  "Thể hiện khả năng, nghĩa vụ, lời khuyên hoặc sự cho phép.",
  "S + can/must/should/might + V (nguyên mẫu).","Không thêm -s sau modal; chọn modal theo ý nghĩa.",
  "You should wear a helmet."),
 ("gerund",("gerunds","verbsving","verbs-of-liking","verbsofliking","verbsoflikinganddisliking"),"Danh động từ (V-ing)",
  "Dạng V-ing có thể làm chủ ngữ/tân ngữ hoặc theo sau một số động từ.",
  "enjoy/avoid/finish + V-ing.","Sau giới từ thường dùng V-ing.",
  "I enjoy reading."),
 ("infinitive",("toinfinitives","bareinfinitives","verbs-toinfinitive","verbswithtoinfinitive"),"Động từ nguyên mẫu",
  "to + V hoặc nguyên mẫu không to tùy động từ đứng trước.",
  "want/decide + to V; can/must/let + V.","Chú ý động từ theo sau yêu cầu dạng riêng.",
  "She wants to learn English."),
 ("phrasal",("phrasalverbs","threewordphrasalverbs"),"Cụm động từ",
  "Một động từ đi với tiểu từ tạo thành nghĩa mới.",
  "Verb + particle/preposition.","Nghĩa của cụm có thể không suy ra từ từng từ.",
  "Please turn off the light."),
 ("possessive",("possessiveadjectives","possessivepronouns","possessivecase"),"Cấu trúc sở hữu",
  "Dùng tính từ sở hữu, đại từ sở hữu hoặc dấu 's để chỉ chủ sở hữu.",
  "my/your/his + noun; mine/yours/his; person's + noun.","Đại từ sở hữu không đi kèm danh từ ngay sau.",
  "This is her book. That one is mine."),
 ("prepositions",("prepositionsofplace","prepositionsoftime"),"Giới từ nơi chốn và thời gian",
  "Dùng in, on, at tùy địa điểm hoặc mốc thời gian.",
  "Thời gian: at + giờ; on + ngày; in + tháng/năm. Nơi chốn: in + không gian, on + bề mặt, at + địa điểm, under + bên dưới, next to + bên cạnh.","Chọn theo ngữ cảnh: on the table (trên bàn), at seven o’clock (lúc 7 giờ).",
  "The cat is under the chair. — Con mèo ở dưới ghế."),
 ("countable",("countableanduncountable","someanyforamount"),"Danh từ đếm được và không đếm được",
  "Danh từ đếm được có số ít/số nhiều; không đếm được thường không dùng a/an.",
  "many + plural countable; much + uncountable; some/any + noun.","Chọn lượng từ theo loại danh từ.",
  "We need some water and two apples."),
 ("imperatives",("imperatives",),"Câu mệnh lệnh",
  "Dùng để đưa hướng dẫn, yêu cầu hoặc lời nhắc.",
  "(Don't) + V (nguyên mẫu).","Thêm please để lịch sự.",
  "Please open the door."),
 ("wish",("wishpastsimple",),"Câu ước với wish",
  "Diễn tả mong muốn khác với thực tế hiện tại.",
  "S + wish(es) + S + V2/ed.","Có thể dùng were cho giả định.",
  "I wish I had more free time."),
 ("cleft",("cleftsentences","itiswasthatwho"),"Câu chẻ (Cleft sentences)",
  "Dùng để nhấn mạnh một thành phần trong câu.",
  "It is/was + emphasized part + that/who + clause.","Thường nhấn mạnh người hoặc thông tin.",
  "It was Lan who helped me."),
 ("causative",("causatives",),"Cấu trúc nhờ hoặc khiến ai làm gì",
  "Nói về việc sắp xếp hoặc nhờ người khác thực hiện.",
  "Chủ động: have + người + V / get + người + to V. Bị động: have/get + vật + V3/ed.","Dạng chủ động nêu người thực hiện; dạng bị động tập trung vào vật được xử lý.",
  "I had my bike repaired."),
 ("compound_nouns",("compoundnouns",),"Danh từ ghép",
  "Danh từ hình thành từ hai hoặc nhiều từ kết hợp để chỉ một đối tượng.",
  "Noun + noun (tùy trường hợp).","Nhận diện trọng âm và cách viết của từ ghép theo từng từ.",
  "A toothbrush is used for cleaning teeth."),
 ("adverbial_clauses",("adverbialclauses","adverbclausesoftime","connectorsalthough"),"Mệnh đề trạng ngữ",
  "Bổ sung ý về thời gian, điều kiện, cách thức, lý do hoặc nhượng bộ.",
  "Main clause + because/although/when/if + subordinate clause.","Liên từ chọn theo mối quan hệ ý nghĩa.",
  "Although it was raining, we went out."),
 ("linking_words",("linkingwordsandphrases","thoughandhowever","althoughthoughandhowever"),"Từ và cụm từ nối",
  "Dùng để làm rõ quan hệ giữa các ý.",
  "Câu 1. However, + mệnh đề. / Câu 1; however, + mệnh đề.",
  "Khác với but, however không nối hai mệnh đề độc lập chỉ bằng một dấu phẩy.",
  "It rained. However, we still played outside."),
 ("linking_verbs",("linkingverbs",),"Động từ nối",
  "Nối chủ ngữ với từ hoặc cụm mô tả chủ ngữ.",
  "S + be/seem/look/become + tính từ (một dạng thường gặp).",
  "Sau động từ nối dùng tính từ để tả chủ ngữ: look happy, không phải look happily theo nghĩa có vẻ vui.",
  "The soup tastes delicious. — Món súp có vị ngon."),
 ("present_participle",("presentparticiple","pastparticipleclauses","perfectparticiple"),"Phân từ và mệnh đề phân từ",
  "Rút gọn hoặc nối các ý khi chủ thể và quan hệ thời gian phù hợp.",
  "V-ing ...; V3/ed ...; Having + V3 ...","Kiểm tra chủ thể của mệnh đề phân từ để tránh hiểu sai.",
  "Having finished his homework, he went out."),
 ("verb_prepositions",("verbswithprepositions",),"Động từ đi với giới từ",
  "Một số động từ đi kèm giới từ nhất định và tạo nghĩa cụ thể.",
  "listen to; depend on; look at + noun.","Học nguyên cụm cùng ngữ cảnh.",
  "She listens to music."),
 ("stative_verbs",("stativeverbs",),"Động từ chỉ trạng thái",
  "Một số động từ chỉ suy nghĩ, cảm xúc hoặc trạng thái thường không dùng ở tiếp diễn.",
  "know/like/believe + simple form (thông thường).","Một số động từ thay đổi nghĩa theo ngữ cảnh.",
  "I know the answer."),
 ("it_distance",("itindicatingdistance",),"It chỉ khoảng cách",
  "Dùng it làm chủ ngữ giả khi nói về khoảng cách.",
  "It is + distance + from A to B.","It không thay cho người/vật cụ thể trong cách dùng này.",
  "It is two kilometres from my house to school."),
)

def _compact(value: str) -> str:
    x=unicodedata.normalize("NFKD",str(value).casefold().replace("đ","d"))
    return "".join(c for c in x if "a"<=c<="z" or c.isdigit())

def _topics(fragments):
    compact=_compact(" ".join(str(x) for x in fragments))
    if not compact:return []
    found=[]
    for row in TOPICS:
        if any(_compact(signal) in compact for signal in row[1]):
            found.append(row)
    # Specific entries before general ones when otherwise overlapping.
    return found

def grammar_teaching_notes(section, *, pages=None, only_slug=None):
    """Return pedagogical bullets and the exact *outline* proof, not fake examples."""
    if not section or not section.get("source") or not section.get("fragments") or not pages:
        return [],[]
    # Defence-in-depth: the syllabus title is not sufficient by itself.
    # Every cited heading must be present as an EXACT PDF-origin row in the
    # caller's SHA/Unit-verified physical page index.
    exact={(str(r.get("page")),r.get("block"),r.get("graph"),r.get("label"))
           for entries in pages.values() for _,r in entries}
    validated=[
        row for row in section["source"]
        if (str(row.get("page")),row.get("block"),row.get("graph"),row.get("label")) in exact
    ]
    if not validated:
        return [],[]
    # Each explanatory trigger must be supported by the verified heading text.
    labels=[str(row.get("label") or "") for row in validated]
    supported={item[0] for item in _topics(labels)}
    selected=[item for item in _topics(section["fragments"]) if item[0] in supported]
    if only_slug is not None:
        selected=[item for item in selected if item[0]==only_slug]
    if not selected:return [],[]
    lines=[
        "- **Giải thích để học (bổ sung từ chủ đề sách):** "
        "Tên chủ điểm được đối chiếu với đề cương Unit; công thức và ví dụ dưới đây "
        "là phần giảng giải minh họa, **không phải câu in nguyên văn trong PDF**."
    ]
    for slug,keys,title,definition,pattern,usage,example in selected:
        lines.extend([
            "- **"+title+" — Khái niệm:** "+definition,
            "  - **Cấu trúc:** "+pattern,
            "  - **Cách dùng:** "+usage,
            "  - **Ví dụ tự đặt:** "+example,
        ])
    # The actual source citation belongs ONLY to the verified topic heading.
    proofs=list({(x.get("page"),x.get("block")):x for x in validated
                 if x.get("page") and x.get("block")}.values())
    return lines,proofs

def primary_source_patterns(profile: dict, pages: dict, *, maximum: int=4):
    """Use only exact original-PDF examples for younger learners (Grades 1–5).

    Early grades often have dialogue/pattern practice without a separate
    Grammar heading; never fabricate a formal grammar table or a book quote.
    Verified 'pages' are already SHA/Unit/physical-block checked by caller.
    """
    grade=int(profile.get("grade") or 0)
    if grade not in (1,2,3,4,5):
        return [],[]
    candidates=[]
    for item in profile.get("language_examples") or ():
        val=str(item.get("text") or "").strip()
        if (not 5<=len(val)<=130 or not re.match(r"^[A-Z]",val)
                or not val.endswith((".", "?", "!"))
                or re.search(r"[{}<>\\|]",val)
                or re.search(r"(?<![A-Za-z])['’](?=[a-z])",val)):
            continue
        for proof in item.get("evidence") or ():
            key=(str(proof.get("page")),str(proof.get("block")))
            if proof.get("graph")!=profile.get("source_graph"):
                continue
            for verified in pages.get(int(proof["page"]),()):
                row=verified[1]
                if (str(row.get("page"))==key[0] and str(row.get("block"))==key[1]
                        and (str(row.get("label") or "").strip()==val
                             or val in str(row.get("label") or ""))):
                    candidates.append((val,row));break
    if not candidates:
        # Some Grade-1 book units contain complete, printed Grammar blocks
        # but the unit profile has no separately indexed language_examples.
        # These are still physically verified original PDF blocks.
        for page,entries in sorted(pages.items()):
            for _,row in entries:
                value=str(row.get("label") or "").strip()
                if (row.get("kind") not in ("grammar","sentence_pattern","example_sentence")
                    or not 12<=len(value)<=105 or not re.match(r"^[A-Z]",value)
                    or not value.endswith((".","?","!"))
                    or re.match(r"^(?:Look|Listen|Read|Point|Match|Write)\b",value,re.I)):
                    continue
                candidates.append((value,row))
    if not candidates:
        return [],[]
    result=[];proofs=[];used=set()
    # Show different sentence shapes first, not four near-identical drills.
    for val,row in sorted(candidates,key=lambda pair: (
            not pair[0].endswith("?"),
            pair[1].get("kind") not in ("grammar","sentence_pattern"),
            len(pair[0]),pair[0])):
        shape="Câu hỏi" if val.endswith("?") else "Câu cảm thán" if val.endswith("!") else "Câu giao tiếp"
        pattern=re.sub(r"\b(?:Bill|Ba|Mai|Lan|Ben|Tony|Laura)\b","[tên]",val)
        key=(shape,pattern.casefold())
        if key in used or sum(item[2]==shape for item in result)>=2:
            continue
        used.add(key);result.append((val,row,shape));proofs.append(row)
        if len(result)>=maximum:break
    lines=[
        "- **Mẫu câu giao tiếp trong sách:** Ở cấp tiểu học, bài học được trình bày "
        "qua câu hỏi, câu trả lời và hoạt động nói; không nhất thiết có mục "
        "Grammar riêng. Những mẫu dưới đây được đối chiếu trực tiếp với "
        "SourceBlock của đúng Unit, không phải công thức ngữ pháp suy đoán."
    ]
    for value,row,shape in result:
        lines.append(f"- **{shape} (PDF trang {row['page']}):** {value}")
    lines.append("- **Cách học:** Đọc mẫu, nhận diện cách hỏi/trả lời rồi "
                 "thay từ vựng phù hợp theo nội dung bài; không tự điền "
                 "đáp án bài tập chưa xác minh.")
    return lines,proofs
