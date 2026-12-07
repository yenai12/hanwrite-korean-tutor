"""Chủ đề, câu hỏi và mục tiêu TOPIK I, không phụ thuộc Streamlit."""

from dataclasses import dataclass

LEVELS = ("Sơ cấp 1", "Sơ cấp 2")


@dataclass(frozen=True)
class Grammar:
    label: str
    meaning: str
    example: str
    pattern: str


@dataclass(frozen=True)
class Vocabulary:
    word: str
    meaning: str
    example: str


@dataclass(frozen=True)
class Question:
    vi: str
    ko: str

    def markdown(self) -> str:
        return f"**{self.vi}**\n\n{self.ko}"


@dataclass(frozen=True)
class Topic:
    id: str
    name: str
    korean: str
    description: str
    grammar_ids: dict[str, tuple[str, ...]]
    vocabulary: tuple[Vocabulary, ...]
    questions: tuple[Question, ...]
    unit_number: int | None = None
    lesson_number: int | None = None
    lesson_title: str = ""
    unit_name: str = ""
    learning_goals: tuple[str, ...] = ()
    learning_goals_ko: tuple[str, ...] = ()

    def grammars(self, level: str) -> tuple[Grammar, ...]:
        return tuple(GRAMMARS[key] for key in self.grammar_ids[level])


@dataclass(frozen=True)
class TopicGroup:
    id: str
    name: str
    topic_ids: tuple[str, ...]


# Pattern chỉ kiểm chứng sự có mặt của dạng ngữ pháp. Gemini vẫn phải xác nhận
# cách dùng đúng trong câu GỐC; không tích mục tiêu do AI tự thêm khi chữa bài.
_BIEUP_SYLLABLES = "".join(chr(0xAC00 + i * 28 + 17) for i in range(19 * 21))
_RIEUL_SYLLABLES = "".join(chr(0xAC00 + i * 28 + 8) for i in range(19 * 21))
_SSANGSIOT_SYLLABLES = "".join(chr(0xAC00 + i * 28 + 20) for i in range(19 * 21))
_PAST_SSANGSIOT = "".join(char for char in _SSANGSIOT_SYLLABLES if char not in "있씻뺏")
_END = r"(?=[.!?,~”’'\s！？]|$)"
_CLAUSE_END = r"(?=[,\s])"
_TOPIC_EXCLUSIONS = (
    "있는|없는|맛있는|재미있는|멋있는|좋은|작은|많은|적은|같은|다른|높은|낮은|넓은|좁은|짧은|젊은|깊은|밝은|맑은|검은|"
    "먹는|입는|읽는|앉는|찍는|씻는|웃는|찾는|듣는|걷는|묻는|만드는|배우는|마시는|만나는|가르치는|기다리는|다니는|보내는|지내는|"
    "좋아하는|공부하는|운동하는|일하는|요리하는|주문하는|시작하는|하는|가는|오는|보는|사는|노는|아는|여는|우는"
)
_TOPIC_PATTERN = rf"(?<![가-힣0-9])(?!(?:{_TOPIC_EXCLUSIONS}){_END})[가-힣0-9]+[은는]{_END}"
_SUBJECT_EXCLUSIONS = (
    "같이|많이|없이|깨끗이|가까이|높이|깊이|멀리|빨리|일찍이|굳이|"
    "고양이|떡볶이|호랑이|거북이|원숭이|오이|종이|놀이|아이|나이|사이|어린이|"
    "휴가|바닷가|작가|화가|국가|결과|평가|물가"
)
_SUBJECT_PATTERN = rf"(?<![가-힣0-9])(?!(?:{_SUBJECT_EXCLUSIONS}){_END})[가-힣0-9]+[이가]{_END}"
_OBJECT_PATTERN = (
    rf"(?<![가-힣0-9])(?!(?:가을|마을|노을){_END})[가-힣0-9]+[을를]"
    rf"(?!\s*(?:거예요|거야|것\s*같|수\s*(?:있|없)|때|줄)){_END}"
)
_POLITE_EOYO_EXCLUSIONS = (
    r"(?<!한국)(?<!(?<![가-힣])영)(?<!일본)(?<!중국)(?<!베트남)(?<!태국)"
    r"(?<!프랑스)(?<!스페인)(?<!독일)(?<!러시아)(?<!외국)(?<!모국)(?<!(?<![가-힣])단)"
)
_GO_EXCLUSIONS = (
    r"(?!(?:하고|그리고|사고|망고|냉장고|수고|최고|교통사고){_END})"
    r"(?!(?:엄마|아빠|부모님|가족|친구|형|누나|언니|오빠|동생|선생님|학생|사람|아이|"
    r"김치|김밥|비빔밥|불고기|밥|빵|물|커피|우유|차|사과|바나나|딸기|과일|책|연필|가방)하고{_END})"
).replace("{_END}", _END)
_BIEUP_WO_STEMS = "더|추|매|어려|쉬|고마|아름다|가까|반가|즐거|무거|가벼|귀여|뜨거|차가|시끄러|무서"

GRAMMARS = {
    "topic": Grammar("은/는", "Nêu chủ đề của câu", "저는 학생이에요.", _TOPIC_PATTERN),
    "subject": Grammar("이/가", "Đánh dấu chủ ngữ", "동생이 있어요.", _SUBJECT_PATTERN),
    "copula": Grammar("이에요/예요", "Là ai, là gì", "저는 민수예요.", rf"(?:이에요|예요){_END}"),
    "object": Grammar("을/를", "Đánh dấu tân ngữ", "김치를 먹어요.", _OBJECT_PATTERN),
    "polite": Grammar(
        "-아/어요",
        "Đuôi câu lịch sự hiện tại",
        "친구를 만나요.",
        rf"(?:아요|해요|가요|와요|봐요|돼요|"
        rf"(?<![{_PAST_SSANGSIOT}]){_POLITE_EOYO_EXCLUSIONS}어요|"
        rf"(?<![가-힣])(?:사|자|타|싸|써|커|꺼|떠|서|내|대|깨)요|비싸요|"
        rf"(?:바|나)빠요|(?:아|고)파요|(?:예|기)뻐요|슬퍼요|건너요|(?:일어|나|맞)서요|"
        rf"(?<!누)(?<!바나)(?<!사우)나요|"
        rf"(?<!샤)(?<!타)(?<!파)워요|"
        rf"(?:마셔|가르쳐|고쳐|다쳐|만져|다녀|기다려|드려|알려|빌려|올려|달려|보여|들려|열려|걸려|바꿔|켜|펴|쳐|져)요|"
        rf"(?:보내|지내|끝내|어때|그래|이래|저래|화내)요|"
        rf"(?:몰|달|빨|놀|골|잘|올)라요|(?:불|길|눌|흘|걸)러요|"
        rf"(?:줘|춰|둬|꿔)요){_END}",
    ),
    "past": Grammar("-았/었어요", "Kể việc đã xảy ra", "공원에 갔어요.", rf"[{_PAST_SSANGSIOT}]어요{_END}"),
    "place": Grammar("에", "Địa điểm hoặc thời gian", "집에 있어요.", rf"[가-힣0-9]+에(?:는|도|만)?{_END}"),
    "action_place": Grammar("에서", "Nơi diễn ra hành động", "집에서 공부해요.", rf"[가-힣0-9]+에서(?:는|도|만)?{_END}"),
    "exist": Grammar(
        "있어요/없어요",
        "Có hoặc không có",
        "언니가 있어요.",
        rf"(?<!맛)(?<!재미)(?<!멋)(?<!고\s)(?<!수\s)(?:있어요|없어요|있었어요|없었어요){_END}",
    ),
    "and_noun": Grammar("하고", "Nối danh từ: và, với", "엄마하고 아빠예요.", rf"[가-힣0-9]+하고{_END}"),
    "and": Grammar(
        "-고",
        "Nối hai hành động, đặc điểm",
        "먹고 쉬어요.",
        rf"(?<![가-힣]){_GO_EXCLUSIONS}[가-힣]+고(?!\s*(?:싶|있)){_END}",
    ),
    "because": Grammar(
        "-아/어서",
        "Nêu lý do đơn giản",
        "맛있어서 좋아해요.",
        rf"(?<![가-힣])(?!(?:에서|그래서|따라서|이어서){_END})"
        rf"(?:(?:가|와|봐|사|자|타|싸|써|커|줘|춰|둬|돼|펴|꺼|(?<!그리고\s)나)서|"
        rf"[가-힣]+(?:아서|어서|해서|여서|워서|셔서|쳐서|녀서|려서|내서|때서|래서|"
        rf"빠서|파서|뻐서|퍼서|라서|러서|와서|봐서|줘서|가서|나서|돼서)){_END}",
    ),
    "want": Grammar("-고 싶어요", "Nói điều mình muốn làm", "한국에 가고 싶어요.", rf"[가-힣]+고\s*싶어요{_END}"),
    "future": Grammar("-(으)ㄹ 거예요", "Nói kế hoạch tương lai", "내일 공부할 거예요.", rf"[{_RIEUL_SYLLABLES}]\s*거예요{_END}"),
    "plan": Grammar("-(으)려고 해요", "Nêu dự định", "한국어를 배우려고 해요.", rf"[가-힣]+(?:으려고|려고)\s*(?:해요|했어요|합니다|합니까){_END}"),
    "can": Grammar("-(으)ㄹ 수 있어요", "Nói khả năng", "김치를 만들 수 있어요.", rf"[{_RIEUL_SYLLABLES}]\s*수\s*(?:있|없)(?:어요|습니다|습니까){_END}"),
    "location_exist_formal": Grammar(
        "에 있습니다(없습니다)",
        "Nói một nơi có hoặc không có cơ sở vật chất nào đó",
        "도서관은 학교 옆에 있습니다.",
        rf"[가-힣0-9]+에(?:는|도|만)?(?:\s+(?!(?:[가-힣]+고|수|맛|재미)\s+(?:있|없))[가-힣0-9]+){{0,5}}"
        rf"\s+(?<!맛)(?<!재미)(?:있|없)(?:습니다|습니까|어요){_END}",
    ),
    "topic_contrast": Grammar("은/는²", "Nêu hoặc đối chiếu thông tin về các địa điểm", "도서관은 큽니다.", _TOPIC_PATTERN),
    "noun_and": Grammar("과/와(하고)", "Nối các danh từ: và", "학교에 도서관과 식당이 있습니다.", rf"[가-힣0-9]+(?:과|와|하고){_END}"),
    "formal_statement": Grammar("-습니다 / -ㅂ니다", "Kết thúc câu trần thuật trang trọng", "교실이 작습니다.", rf"(?:습니다|[{_BIEUP_SYLLABLES}]니다){_END}"),
    "formal_question": Grammar("-습니까? / -ㅂ니까?", "Kết thúc câu hỏi trang trọng", "교실이 작습니까?", rf"(?:습니까|[{_BIEUP_SYLLABLES}]니까){_END}"),
    "come_from": Grammar(
        "에서 오다",
        "Nói nơi xuất thân hoặc nơi đi từ đó đến",
        "유키 씨가 일본에서 왔습니다.",
        rf"[가-힣0-9]+에서\s+(?:왔습니다|왔습니까|왔어요|옵니다|옵니까|와요|온|왔고|오고){_END}",
    ),
    "together": Grammar("과/와 같이(하고 같이)", "Làm việc gì cùng với ai", "친구하고 같이 음악을 듣습니다.", rf"[가-힣0-9]+(?:과|와|하고)\s+같이{_END}"),
    "go_to": Grammar(
        "에 가다",
        "Nói địa điểm mình đến",
        "저는 고향에 갑니다.",
        rf"[가-힣0-9]+에\s+(?:갑니다|갑니까|가요|갔습니다|갔습니까|갔어요|가세요|갑시다|갈까요|가고|갈|가려고|가겠습니다){_END}",
    ),
    "want_basic": Grammar(
        "-고 싶다",
        "Bày tỏ mong muốn làm một việc",
        "저는 고향에 가고 싶습니다.",
        rf"[가-힣]+고\s*싶(?:습니다|습니까|어요|었어요|었습니다|다){_END}",
    ),
    "negative_long": Grammar(
        "-지 않다",
        "Phủ định một hành động hoặc đặc điểm",
        "고향은 복잡하지 않습니다.",
        rf"[가-힣]+지\s*않(?:습니다|습니까|아요|았어요|았습니다|다|고|지만|아서){_END}",
    ),
    "and_description": Grammar(
        "-고¹",
        "Nối hai đặc điểm của địa điểm hoặc con người",
        "경복궁은 조용하고 아름답습니다.",
        rf"(?<![가-힣]){_GO_EXCLUSIONS}[가-힣]+고{_CLAUSE_END}(?!\s*(?:싶|있))",
    ),
    "time_at": Grammar(
        "에¹",
        "Đánh dấu thời điểm diễn ra hoạt động",
        "저는 오전에 한국어를 공부합니다.",
        rf"(?:[가-힣0-9]+\s*(?:(?<!도)시(?:\s*반)?|(?<!인)분|요일|년|월|(?<!독)(?<!과)(?<!메)(?<!스타)일|교시)|"
        rf"(?:이번|다음|지난|매|한|두|세|네|[0-9]+)\s*(?:주|달)|"
        rf"(?<![가-힣])(?:오전|오후|아침|점심|저녁|주말|밤|낮|새벽|봄|여름|가을|겨울|생일|전|후|뒤)|"
        rf"(?:여름|겨울)?방학|(?:여름|겨울)?휴가|(?:아침|점심|저녁|수업|쉬는\s*)?시간)에(?:는|도|만)?{_END}",
    ),
    "from_until": Grammar(
        "부터 … 까지",
        "Nêu thời gian bắt đầu và kết thúc",
        "저는 아홉 시부터 열두 시까지 공부합니다.",
        rf"[가-힣0-9]+부터[ \t]+[가-힣0-9:,\t ]+까지(?:예요|입니다|는|도|만)?{_END}",
    ),
    "formal_request": Grammar("-(으)십시오", "Đề nghị hoặc hướng dẫn một cách trang trọng", "의자에 앉으십시오.", rf"[가-힣]+(?:으십시오|십시오){_END}"),
    "classroom_shall": Grammar("-(으)ㄹ까요?¹", "Hỏi ý kiến về việc sẽ làm trong lớp học", "제가 창문을 닫을까요?", rf"[가-힣]+까요{_END}"),
    "what_kind": Grammar("무슨", "Hỏi loại hoặc tên món, sự vật", "무슨 음식을 좋아합니까?", rf"(?<![가-힣])무슨{_CLAUSE_END}"),
    "rieul_verbs": Grammar(
        "ㄹ 동사",
        "Chia động từ có 받침 ㄹ: 만들다 → 만듭니다",
        "저는 집에서 김밥을 만듭니다.",
        rf"(?:[가-힣0-9]+에\s+(?:삽니다|삽니까|사세요|사는)|"
        rf"(?<![가-힣])(?:(?:살|팔|놀|알|달)(?:아요|았어요|았습니다|까요)|"
        rf"(?:만들|힘들|열|들|울|불|멀|길)(?:어요|었어요|었습니다|까요)|"
        rf"(?:만듭|엽|듭|웁|붑|멉|깁|팝|놉|압|답)(?:니다|니까|시다)|"
        rf"(?:만드|여|드|우|부|파|노|아|다)(?:세요|십시오|는))){_END}",
    ),
    "food_shall": Grammar("-(으)ㄹ까요?²", "Cùng bàn bạc việc chọn món hoặc gọi món", "불고기를 주문할까요?", rf"[가-힣]+까요{_END}"),
    "lets_formal": Grammar("-읍시다 / -ㅂ시다", "Rủ hoặc đề nghị cùng làm một việc", "같이 비빔밥을 먹읍시다.", rf"(?:[가-힣]+읍시다|[{_BIEUP_SYLLABLES}]시다){_END}"),
    "and_sequence": Grammar(
        "-고²",
        "Nối các hoạt động theo thứ tự trước, sau",
        "저는 아침을 먹고 학교에 가요.",
        rf"(?<![가-힣]){_GO_EXCLUSIONS}[가-힣]+고{_CLAUSE_END}(?!\s*(?:싶|있))",
    ),
    "digeut_verbs": Grammar(
        "ㄷ 동사",
        "Chia động từ ㄷ bất quy tắc: 듣다 → 들어요, 걷다 → 걸어요",
        "저는 집에서 음악을 들어요.",
        rf"(?<![가-힣])(?:"
        rf"(?:들|걸|물|실)(?:어요|었어요|었습니다|어서|으면|으니까|으세요|으십시오|을까요|을(?=\s*(?:거|수|때|것)))|"
        rf"깨달(?:아요|았어요|았습니다|아서|으면|으니까|으세요|으십시오|을까요|을(?=\s*(?:거|수|때|것)))|"
        rf"걸어(?:가요|갔어요|갔습니다|가서|가면|가니까|가세요|갑니다|갑니까|갈까요|갈(?=\s*(?:거|수|때|것))|"
        rf"와요|왔어요|왔습니다|와서|오면|오니까|오세요|옵니다|옵니까|올까요|올(?=\s*(?:거|수|때|것)))|"
        rf"(?:물|들)어(?:봐요|봤어요|봤습니다|봐서|보면|보니까|보세요|보십시오|봅니다|봅니까|볼까요|볼(?=\s*(?:거|수|때|것)))"
        rf"){_END}",
    ),
    "purpose_visit": Grammar(
        "-(으)러",
        "Nói mục đích đi hoặc đến một nơi",
        "저는 농구를 하러 공원에 가요.",
        rf"(?<![가-힣])(?!(?:여러|일부러|눌러|불러|흘러|달러|컬러)(?=[,\s]|$))"
        rf"[가-힣]+(?<!일부)(?<!눌)(?<!불)(?<!흘)(?<!달)(?<!컬)(?:으러|러){_CLAUSE_END}",
    ),
    "but_basic": Grammar(
        "-지만",
        "Nối hai ý tương phản đơn giản",
        "주말에는 바쁘지만 친구를 만나요.",
        rf"(?<![가-힣])(?!하지만{_END})[가-힣]+지만{_END}",
    ),
    "bieup_verbs": Grammar(
        "ㅂ 동사",
        "Chia thân từ ㅂ bất quy tắc: 춥다 → 추워요 / 추울 거예요",
        "주말에는 날씨가 추울 거예요.",
        rf"(?<![가-힣])(?:"
        rf"(?:{_BIEUP_WO_STEMS})(?:워(?:요|서|도)?|웠(?:어요|습니다)|운|우(?:면|니까)|울(?:까요|(?=\s*(?:거예요|것\s*같|수|때))))|"
        rf"도(?:와(?:요|서|도|줘요|줬어요|주세요|주십시오)?|왔(?:어요|습니다)|운|우(?:면|니까)|울(?:까요|(?=\s*(?:거예요|것\s*같|수|때))))"
        rf"){_END}",
    ),
}

TOPICS = (
    Topic(
        "introduction", "Giới thiệu bản thân", "자기소개", "Một lời chào, một câu chuyện về bạn.",
        {LEVELS[0]: ("topic", "copula", "polite"), LEVELS[1]: ("topic", "because", "want")},
        (Vocabulary("이름", "tên", "제 이름은 민수예요."),
         Vocabulary("학생", "học sinh, sinh viên", "저는 학생이에요."),
         Vocabulary("취미", "sở thích", "제 취미는 독서예요."),
         Vocabulary("살다", "sống", "저는 하노이에 살아요.")),
        (Question("Bạn tên là gì? Hãy thử viết một câu giới thiệu tên.", "이름이 뭐예요?"),
         Question("Bạn đến từ đâu hoặc đang sống ở đâu?", "어디에 살아요?"),
         Question("Bạn làm nghề gì hoặc thích làm gì?", "무슨 일을 해요? 무엇을 좋아해요?"),
         Question("Vì sao bạn học tiếng Hàn, hoặc bạn muốn làm gì?", "왜 한국어를 배워요? 무엇을 하고 싶어요?")),
    ),
    Topic(
        "weekend", "Cuối tuần của tôi", "나의 주말", "Kể lại những điều nhỏ bé làm nên cuối tuần của bạn.",
        {LEVELS[0]: ("past", "action_place", "object"), LEVELS[1]: ("past", "and", "because")},
        (Vocabulary("주말", "cuối tuần", "주말에 쉬었어요."),
         Vocabulary("친구", "bạn bè", "친구를 만났어요."),
         Vocabulary("공원", "công viên", "공원에서 걸었어요."),
         Vocabulary("쉬다", "nghỉ ngơi", "집에서 쉬었어요.")),
        (Question("Cuối tuần vừa rồi bạn đã làm gì?", "지난 주말에 무엇을 했어요?"),
         Question("Bạn đã ở đâu hoặc đến đâu?", "어디에 갔어요?"),
         Question("Bạn đã làm gì cùng ai?", "누구하고 무엇을 했어요?"),
         Question("Bạn thấy cuối tuần đó thế nào? Vì sao?", "주말이 어땠어요? 왜요?")),
    ),
    Topic(
        "family", "Gia đình", "우리 가족", "Giới thiệu những người thân yêu theo những điều bạn muốn kể.",
        {LEVELS[0]: ("subject", "exist", "and_noun"), LEVELS[1]: ("subject", "and", "because")},
        (Vocabulary("가족", "gia đình", "우리 가족은 네 명이에요."),
         Vocabulary("부모님", "bố mẹ", "부모님은 집에 계세요."),
         Vocabulary("동생", "em", "동생이 한 명 있어요."),
         Vocabulary("함께", "cùng nhau", "함께 밥을 먹어요.")),
        (Question("Gia đình bạn có những ai hoặc có mấy người?", "가족이 몇 명이에요?"),
         Question("Hãy giới thiệu một người trong gia đình bạn.", "가족 한 명을 소개해 주세요."),
         Question("Người đó có tính cách hoặc sở thích gì?", "그 사람은 무엇을 좋아해요?"),
         Question("Bạn thường làm gì cùng gia đình?", "가족하고 함께 무엇을 해요?")),
    ),
    Topic(
        "food", "Món ăn yêu thích", "좋아하는 음식", "Viết về một món ăn khiến bạn thấy vui.",
        {LEVELS[0]: ("object", "polite", "action_place"), LEVELS[1]: ("object", "because", "can")},
        (Vocabulary("음식", "món ăn", "이 음식을 좋아해요."),
         Vocabulary("맛있다", "ngon", "김밥이 맛있어요."),
         Vocabulary("맵다", "cay", "김치가 매워요."),
         Vocabulary("먹다", "ăn", "저는 김밥을 먹어요.")),
        (Question("Bạn thích món ăn nào nhất?", "어떤 음식을 좋아해요?"),
         Question("Món ăn đó có vị thế nào?", "그 음식은 맛이 어때요?"),
         Question("Bạn thường ăn món đó ở đâu hoặc cùng ai?", "어디에서 누구하고 먹어요?"),
         Question("Vì sao bạn thích món đó? Bạn có thể tự nấu không?", "왜 좋아해요? 직접 만들 수 있어요?")),
    ),
    Topic(
        "future", "Kế hoạch tương lai", "앞으로의 계획", "Bắt đầu với một mong muốn và vài dự định thật gần.",
        {LEVELS[0]: ("want", "place", "object"), LEVELS[1]: ("future", "plan", "want")},
        (Vocabulary("내년", "năm sau", "내년에 한국에 갈 거예요."),
         Vocabulary("여행", "du lịch", "여행을 하고 싶어요."),
         Vocabulary("공부하다", "học", "매일 한국어를 공부해요."),
         Vocabulary("계획", "kế hoạch", "제 계획은 한국 여행이에요.")),
        (Question("Trong tương lai gần bạn muốn làm gì?", "앞으로 무엇을 하고 싶어요?"),
         Question("Bạn muốn thực hiện điều đó khi nào hoặc ở đâu?", "언제 어디에서 하고 싶어요?"),
         Question("Bạn định chuẩn bị điều gì?", "무엇을 준비하려고 해요?"),
         Question("Bạn mong đợi điều gì từ kế hoạch này?", "무엇을 배우고 싶어요?")),
    ),
)

def _curriculum_topic(
    unit: int, lesson: int, unit_name: str, korean: str, title: str,
    goal_vi: str, goal_ko: str, grammars: tuple[str, ...],
    vocabulary: tuple[Vocabulary, ...], questions: tuple[Question, ...],
) -> Topic:
    """Hai trình độ đều giữ đúng mục tiêu tiểu bài do giáo viên cung cấp."""
    return Topic(
        id=f"unit{unit:02d}_lesson{lesson}",
        name=f"Bài {unit}.{lesson} · {unit_name}",
        korean=korean,
        description=goal_vi,
        grammar_ids={level: grammars for level in LEVELS},
        vocabulary=vocabulary,
        questions=questions,
        unit_number=unit,
        lesson_number=lesson,
        lesson_title=title,
        unit_name=unit_name,
        learning_goals=(goal_vi,),
        learning_goals_ko=(goal_ko,),
    )


CURRICULUM_TOPICS = (
    _curriculum_topic(
        3, 1, "Trường học", "학교", "도서관이 어디에 있습니까?",
        "Mô tả được vị trí các cơ sở vật chất trong trường.",
        "학교 시설물의 위치를 설명할 수 있다.",
        ("location_exist_formal", "topic_contrast"),
        (Vocabulary("도서관", "thư viện", "도서관은 학교 옆에 있습니다."),
         Vocabulary("교실", "phòng học", "교실은 이 층에 있습니다."),
         Vocabulary("식당", "nhà ăn", "식당은 일 층에 있습니다."),
         Vocabulary("옆", "bên cạnh", "도서관은 식당 옆에 있습니다.")),
        (Question("Thư viện trường bạn ở đâu? Hãy viết một câu dùng 에 있습니다.", "도서관은 어디에 있습니까?"),
         Question("Phòng học của bạn ở đâu?", "교실은 어디에 있습니까?"),
         Question("Nhà ăn của trường nằm ở đâu?", "식당은 어디에 있습니까?"),
         Question("Ở trường bạn không có cơ sở vật chất nào? Hãy thử dùng 에 없습니다.", "학교에 무엇이 없습니까?")),
    ),
    _curriculum_topic(
        3, 2, "Trường học", "학교", "교실이 작습니다",
        "Mô tả được các cơ sở vật chất trong trường.",
        "학교 시설물에 대해서 설명할 수 있다.",
        ("noun_and", "formal_statement", "formal_question"),
        (Vocabulary("교실", "phòng học", "교실이 작습니다."),
         Vocabulary("운동장", "sân trường, sân thể thao", "운동장이 큽니다."),
         Vocabulary("크다", "to, lớn", "도서관과 식당이 큽니다."),
         Vocabulary("작다", "nhỏ", "이 교실이 작습니까?")),
        (Question("Phòng học của bạn to hay nhỏ? Hãy dùng đuôi câu trang trọng.", "교실이 큽니까? 작습니까?"),
         Question("Kể tên hai cơ sở vật chất của trường trong một câu dùng 과/와 hoặc 하고.", "학교에 무엇과 무엇이 있습니까?"),
         Question("Hãy mô tả sân trường hoặc thư viện bằng một câu kết thúc với -습니다/-ㅂ니다.", "운동장이 어떻습니까?"),
         Question("Tự viết một câu hỏi trang trọng về cơ sở vật chất của trường, dùng -습니까?/-ㅂ니까?.", "학교에 대해 질문해 보세요.")),
    ),
    _curriculum_topic(
        4, 1, "Bạn bè", "친구", "유키 씨가 일본에서 왔습니다",
        "Giới thiệu được một người bạn.",
        "친구를 소개할 수 있다.",
        ("come_from", "object"),
        (Vocabulary("친구", "bạn bè", "유키 씨는 제 친구입니다."),
         Vocabulary("일본", "Nhật Bản", "유키 씨가 일본에서 왔습니다."),
         Vocabulary("베트남", "Việt Nam", "제 친구는 베트남에서 왔습니다."),
         Vocabulary("학생", "học sinh, sinh viên", "제 친구는 학생입니다.")),
        (Question("Người bạn bạn muốn giới thiệu tên là gì?", "친구의 이름이 무엇입니까?"),
         Question("Người bạn ấy đến từ đâu? Hãy dùng 에서 왔습니다.", "친구가 어디에서 왔습니까?"),
         Question("Người bạn ấy làm nghề gì hoặc là học sinh như thế nào?", "친구는 학생입니까? 무슨 일을 합니까?"),
         Question("Người bạn ấy học ngôn ngữ nào hoặc thích điều gì? Hãy thử dùng 을/를.", "친구가 무엇을 공부합니까?")),
    ),
    _curriculum_topic(
        4, 2, "Bạn bè", "친구", "유키 씨가 집에서 음악을 듣습니다",
        "Mô tả được những việc làm ở các địa điểm khác nhau.",
        "다양한 장소에서 하는 일을 설명할 수 있다.",
        ("action_place", "together"),
        (Vocabulary("음악", "âm nhạc", "친구가 집에서 음악을 듣습니다."),
         Vocabulary("듣다", "nghe", "저는 친구와 같이 음악을 듣습니다."),
         Vocabulary("도서관", "thư viện", "친구가 도서관에서 공부합니다."),
         Vocabulary("같이", "cùng nhau", "친구하고 같이 운동합니다.")),
        (Question("Bạn của bạn thường làm gì ở nhà? Hãy dùng 에서.", "친구가 집에서 무엇을 합니까?"),
         Question("Người bạn ấy thường học ở đâu?", "친구가 어디에서 공부합니까?"),
         Question("Bạn thường làm gì cùng người bạn ấy? Hãy dùng 과/와 같이 hoặc 하고 같이.", "친구하고 같이 무엇을 합니까?"),
         Question("Hai bạn còn làm gì ở một địa điểm khác?", "다른 장소에서 친구와 같이 무엇을 합니까?")),
    ),
    _curriculum_topic(
        5, 1, "Quê hương", "고향", "저는 고향에 가고 싶습니다",
        "Nói được những việc mình muốn làm.",
        "하고 싶은 일을 설명할 수 있다.",
        ("go_to", "want_basic"),
        (Vocabulary("고향", "quê hương", "저는 고향에 가고 싶습니다."),
         Vocabulary("가다", "đi", "주말에 고향에 갑니다."),
         Vocabulary("친구", "bạn bè", "고향에서 친구를 만나고 싶습니다."),
         Vocabulary("만나다", "gặp", "저는 가족을 만나고 싶습니다.")),
        (Question("Bạn muốn đến đâu? Hãy viết một câu dùng 에 가고 싶습니다.", "어디에 가고 싶습니까?"),
         Question("Ở quê hương hoặc nơi đó, bạn muốn làm gì?", "거기에서 무엇을 하고 싶습니까?"),
         Question("Bạn muốn gặp ai ở đó?", "누구를 만나고 싶습니까?"),
         Question("Bạn muốn đến đó vào lúc nào?", "언제 거기에 가고 싶습니까?")),
    ),
    _curriculum_topic(
        5, 2, "Quê hương", "고향", "경복궁은 조용하고 아름답습니다",
        "Mô tả được đặc điểm của địa điểm và con người.",
        "장소와 사람의 특징을 설명할 수 있다.",
        ("negative_long", "and_description"),
        (Vocabulary("조용하다", "yên tĩnh", "고향은 조용합니다."),
         Vocabulary("아름답다", "đẹp", "경복궁은 조용하고 아름답습니다."),
         Vocabulary("친절하다", "thân thiện, tốt bụng", "고향 사람들은 친절합니다."),
         Vocabulary("복잡하다", "đông đúc, phức tạp", "이곳은 복잡하지 않습니다.")),
        (Question("Quê hương hoặc một nơi bạn biết có đặc điểm gì?", "고향은 어떻습니까?"),
         Question("Hãy nối hai đặc điểm của nơi đó trong một câu dùng -고¹.", "그곳은 조용하고 아름답습니까?"),
         Question("Nơi đó không có đặc điểm gì? Hãy thử dùng -지 않습니다.", "그곳은 복잡합니까?"),
         Question("Con người ở nơi đó có đặc điểm gì?", "그곳 사람들은 어떻습니까?")),
    ),
    _curriculum_topic(
        6, 1, "Sinh hoạt ở trường", "학교생활", "저는 오전에 한국어를 공부합니다",
        "Mô tả được lịch sinh hoạt bằng các mốc thời gian.",
        "시간을 사용해서 일과를 설명할 수 있다.",
        ("time_at", "from_until"),
        (Vocabulary("오전", "buổi sáng, trước trưa", "저는 오전에 한국어를 공부합니다."),
         Vocabulary("오후", "buổi chiều, sau trưa", "오후에 도서관에 갑니다."),
         Vocabulary("수업", "giờ học, buổi học", "수업은 아홉 시에 시작합니다."),
         Vocabulary("시작하다", "bắt đầu", "한국어 수업은 오전에 시작합니다.")),
        (Question("Bạn đến trường hoặc bắt đầu học lúc mấy giờ? Hãy dùng 에¹.", "몇 시에 학교에 갑니까?"),
         Question("Buổi sáng bạn học gì?", "오전에 무엇을 공부합니까?"),
         Question("Bạn học từ mấy giờ đến mấy giờ? Hãy dùng 부터 … 까지.", "몇 시부터 몇 시까지 공부합니까?"),
         Question("Buổi chiều bạn làm gì và vào lúc nào?", "오후에 몇 시에 무엇을 합니까?")),
    ),
    _curriculum_topic(
        6, 2, "Sinh hoạt ở trường", "학교생활", "의자에 앉으십시오",
        "Nói được về sinh hoạt trong trường học.",
        "학교생활을 이야기할 수 있다.",
        ("formal_request", "classroom_shall"),
        (Vocabulary("의자", "ghế", "의자에 앉으십시오."),
         Vocabulary("앉다", "ngồi", "여기에 앉으십시오."),
         Vocabulary("창문", "cửa sổ", "창문을 여십시오."),
         Vocabulary("열다", "mở", "제가 창문을 열까요?")),
        (Question("Viết lời mời một người ngồi xuống ghế, dùng -(으)십시오.", "의자에 앉다 → 어떻게 말합니까?"),
         Question("Viết lời đề nghị một bạn mở sách trong lớp, dùng đuôi câu trang trọng.", "책을 펴다 → 어떻게 말합니까?"),
         Question("Viết lời đề nghị một bạn mở cửa sổ.", "창문을 열다 → 어떻게 말합니까?"),
         Question("Tự viết một câu hỏi xin ý kiến về việc bạn sẽ làm trong lớp, dùng -(으)ㄹ까요?¹.", "교실에서 무엇을 할까요?")),
    ),
    _curriculum_topic(
        7, 1, "Ẩm thực", "음식", "저는 한식을 좋아합니다",
        "Nói được điều mình thích.",
        "좋아하는 것을 말할 수 있다.",
        ("what_kind", "rieul_verbs"),
        (Vocabulary("무슨", "gì, loại nào", "무슨 음식을 좋아합니까?"),
         Vocabulary("한식", "món ăn Hàn Quốc", "저는 한식을 좋아합니다."),
         Vocabulary("만들다", "làm, chế biến", "저는 집에서 김밥을 만듭니다."),
         Vocabulary("팔다", "bán", "이 가게는 김밥을 팝니다.")),
        (Question("Bạn thích món ăn nào?", "무슨 음식을 좋아합니까?"),
         Question("Bạn thường tự làm món gì? Hãy chia 만들다 với đuôi trang trọng.", "무슨 음식을 만듭니까?"),
         Question("Một cửa hàng bạn biết bán món gì? Hãy thử dùng 팔다.", "그 가게에서 무슨 음식을 팝니까?"),
         Question("Tự viết một câu hỏi bạn bè thích loại món ăn nào, bắt đầu bằng 무슨.", "음식에 대해 질문해 보세요. (무슨)")),
    ),
    _curriculum_topic(
        7, 2, "Ẩm thực", "음식", "몇 인분 주문할까요?",
        "Gọi được món ăn và mô tả được món ăn.",
        "음식을 주문하고 음식에 대해서 설명할 수 있다.",
        ("food_shall", "lets_formal"),
        (Vocabulary("주문하다", "gọi món, đặt món", "불고기를 주문할까요?"),
         Vocabulary("인분", "suất ăn, phần ăn", "비빔밥 이 인분을 주문합시다."),
         Vocabulary("비빔밥", "cơm trộn", "같이 비빔밥을 먹읍시다."),
         Vocabulary("물", "nước", "물을 마십시다.")),
        (Question("Viết một câu hỏi bàn bạc với bạn xem nên ăn món gì, dùng -(으)ㄹ까요?².", "무슨 음식을 먹을까요?"),
         Question("Viết một câu hỏi bàn bạc về số phần ăn cần gọi.", "몇 인분 주문할까요?"),
         Question("Chọn một món và viết lời rủ bạn cùng gọi hoặc cùng ăn, dùng -읍시다/-ㅂ시다.", "무엇을 주문할까요?"),
         Question("Viết lời rủ cùng uống nước hoặc chọn thêm một món ăn đơn giản.", "같이 무엇을 마실까요?")),
    ),
    _curriculum_topic(
        8, 1, "Sinh hoạt hằng ngày", "하루 생활", "저는 내일 바쁘지 않아요",
        "Nói được ngày tháng và thứ trong tuần.",
        "날짜와 요일을 말할 수 있다.",
        ("copula", "polite"),
        (Vocabulary("오늘", "hôm nay", "오늘은 월요일이에요."),
         Vocabulary("내일", "ngày mai", "저는 내일 바쁘지 않아요."),
         Vocabulary("요일", "thứ trong tuần", "오늘은 무슨 요일이에요?"),
         Vocabulary("바쁘다", "bận", "저는 오늘 바빠요.")),
        (Question("Hôm nay là ngày bao nhiêu? Hãy dùng 이에요/예요.", "오늘은 몇 월 며칠이에요?"),
         Question("Hôm nay hoặc ngày mai là thứ mấy?", "내일은 무슨 요일이에요?"),
         Question("Hôm nay bạn có bận không? Hãy dùng đuôi -아/어요.", "오늘 바빠요?"),
         Question("Ngày mai bạn làm gì? Hãy viết một câu đơn giản.", "내일 무엇을 해요?")),
    ),
    _curriculum_topic(
        8, 2, "Sinh hoạt hằng ngày", "하루 생활", "저는 아침을 먹고 학교에 가요",
        "Mô tả được lịch sinh hoạt trong một ngày.",
        "하루 일과를 설명할 수 있다.",
        ("and_sequence", "digeut_verbs"),
        (Vocabulary("아침", "buổi sáng, bữa sáng", "저는 아침을 먹고 학교에 가요."),
         Vocabulary("학교", "trường học", "저는 학교에 걸어가요."),
         Vocabulary("걷다", "đi bộ", "저는 아침에 걸어요."),
         Vocabulary("듣다", "nghe", "저는 집에서 음악을 들어요.")),
        (Question("Buổi sáng bạn làm gì rồi đi học? Hãy nối các hoạt động bằng -고².", "아침에 무엇을 하고 학교에 가요?"),
         Question("Bạn đi bộ ở đâu hoặc lúc nào? Hãy chia 걷다 thành 걸어요.", "어디에서 걸어요?"),
         Question("Ở nhà bạn nghe gì? Hãy thử dùng dạng 들어요 của 듣다.", "집에서 무엇을 들어요?"),
         Question("Buổi tối bạn làm gì rồi nghỉ ngơi? Viết một câu dùng -고².", "저녁에 무엇을 하고 쉬어요?")),
    ),
    _curriculum_topic(
        9, 1, "Cuối tuần", "주말", "저는 주말에 친구들과 같이 농구를 해요",
        "Nói được về các hoạt động cuối tuần.",
        "주말 활동에 대해서 이야기할 수 있다.",
        ("purpose_visit", "but_basic"),
        (Vocabulary("주말", "cuối tuần", "저는 주말에 친구를 만나요."),
         Vocabulary("농구", "bóng rổ", "친구들과 같이 농구를 해요."),
         Vocabulary("공원", "công viên", "농구를 하러 공원에 가요."),
         Vocabulary("바쁘다", "bận", "바쁘지만 친구를 만나요.")),
        (Question("Cuối tuần bạn thường làm gì?", "주말에 무엇을 해요?"),
         Question("Bạn đi đâu để làm việc gì? Hãy dùng -(으)러.", "무엇을 하러 어디에 가요?"),
         Question("Viết hai ý tương phản về cuối tuần trong một câu dùng -지만.", "주말에 바쁘지만 무엇을 해요?"),
         Question("Bạn làm hoạt động cuối tuần cùng ai?", "주말에 누구하고 같이 무엇을 해요?")),
    ),
    _curriculum_topic(
        9, 2, "Cuối tuần", "주말", "저는 집에서 쉴 거예요",
        "Nói được những kế hoạch khác nhau.",
        "여러 가지 계획을 말할 수 있다.",
        ("future", "bieup_verbs"),
        (Vocabulary("쉬다", "nghỉ ngơi", "저는 집에서 쉴 거예요."),
         Vocabulary("계획", "kế hoạch", "주말 계획이 있어요."),
         Vocabulary("춥다", "lạnh", "주말에는 날씨가 추울 거예요."),
         Vocabulary("덥다", "nóng", "내일은 더울 거예요.")),
        (Question("Cuối tuần tới bạn sẽ làm gì? Hãy dùng -(으)ㄹ 거예요.", "이번 주말에 무엇을 할 거예요?"),
         Question("Bạn nghĩ thời tiết cuối tuần sẽ thế nào? Hãy thử chia 춥다 hoặc 덥다.", "주말에는 추울 거예요? 더울 거예요?"),
         Question("Bạn sẽ nghỉ ngơi hoặc gặp bạn bè ở đâu?", "어디에서 쉴 거예요?"),
         Question("Bạn còn có kế hoạch gì khác vào cuối tuần?", "주말에 또 무엇을 할 거예요?")),
    ),
)

# TOPICS là danh mục phẳng để session, checklist và xuất Word dùng ID ổn định.
# TOPIC_GROUPS phục vụ bộ chọn hai cấp: chủ đề lớn → một trong hai tiểu bài.
_GENERAL_TOPICS = TOPICS
TOPICS = _GENERAL_TOPICS + CURRICULUM_TOPICS
TOPIC_BY_ID = {topic.id: topic for topic in TOPICS}
TOPIC_GROUPS = tuple(
    TopicGroup(topic.id, topic.name, (topic.id,)) for topic in _GENERAL_TOPICS
) + tuple(
    TopicGroup(
        f"unit{unit:02d}",
        TOPIC_BY_ID[f'unit{unit:02d}_lesson1'].unit_name,
        (f"unit{unit:02d}_lesson1", f"unit{unit:02d}_lesson2"),
    )
    for unit in range(3, 10)
)

# Giới hạn ngữ pháp cho toàn bộ đầu ra; mục tiêu chủ đề là tập con của danh sách.
LEVEL_GRAMMAR_ALLOWLIST = {
    LEVELS[0]: "이에요/예요, 입니다/입니까, -아요/어요, -습니다/ㅂ니다, -았/었-, -(으)ㄹ 거예요/겁니다, "
               "은/는, 이/가, 을/를, 에, 에서, 도, 만, 의, 하고, 와/과, 부터/까지, 안/못, 있어요/없어요, "
               "-고 싶다, -고, -아서/어서, -지만, -(으)니까, -기 때문에, -(으)러 가다, -(으)ㄹ 수 있다/없다, "
               "-(으)면, -고 있다, -(으)ㄴ/는데, (으)세요, số đếm/lượng từ cơ bản và trạng từ tần suất/mức độ "
               "(자주, 항상, 보통, 가끔, 아주, 정말, 조금)",
    LEVELS[1]: "toàn bộ Sơ cấp 1; thêm -(으)려고 해요, -아/어 봤어요, -아/어야 해요, -(으)ㄴ/는 + danh từ",
}
