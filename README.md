# Hanwrite — Gia sư luyện viết tiếng Hàn

Ứng dụng Python/Streamlit bằng tiếng Việt, dành cho người học Sơ cấp 1–2 (TOPIK I). Gia sư giúp phát triển đoạn văn hoặc bài văn nhiều đoạn theo mạch tư duy của học sinh, từ ý tưởng đến bài hoàn chỉnh, không đặt định mức số câu. Học sinh nhận góp ý, chủ động yêu cầu đánh giá và tải phiếu Word. Đây là hoạt động luyện viết cho người học TOPIK I, không mô phỏng phần thi viết chính thức của TOPIK I.

## Cài đặt và chạy

Cần **Python 3.11 trở lên** và khóa API từ [DeepSeek Platform](https://platform.deepseek.com/api_keys) (`DEEPSEEK_API_KEY` để chạy **`deepseek-flash`**), tùy chọn thêm [Groq Console](https://console.groq.com/keys) (`GROQ_API_KEY`) và/hoặc [Google AI Studio](https://aistudio.google.com/apikey) (`GEMINI_API_KEY`) làm dự phòng.

```powershell
cd D:\tienghan
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade -r requirements.txt
Copy-Item .env.example .env
```

Chủ ứng dụng mở `.env`, điền `DEEPSEEK_API_KEY` (và tùy chọn `GROQ_API_KEY` / `GEMINI_API_KEY` làm dự phòng) **một lần trên máy chủ**. Ứng dụng chỉ dùng khóa máy chủ, không có ô nhập/xem khóa cho học sinh. Thứ tự đọc cấu hình: `.env`, biến môi trường (`DEEPSEEK_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY`/`GOOGLE_API_KEY`), rồi Streamlit Secrets. Khóa không được lưu trong `session_state`, hội thoại hoặc phiếu Word, không đưa xuống giao diện và không commit lên GitHub.

Khi dùng Streamlit Cloud, lưu khóa một lần trong **App settings → Secrets**, ví dụ:

```toml
DEEPSEEK_API_KEY = "DAN_KHOA_DEEPSEEK_CUA_BAN_VAO_DAY"
DEEPSEEK_MODEL = "deepseek-flash"
GROQ_API_KEY = "DAN_KHOA_GROQ_DU_PHONG_NEU_CO"
GROQ_MODEL = "qwen/qwen3.8-27b"
GEMINI_API_KEY = "DAN_KHOA_GEMINI_DU_PHONG_NEU_CO"
GEMINI_MODEL = "gemini-4-hydrogen"
GEMINI_THINKING_LEVEL = "LOW"
```

Giá trị trong Secrets tiếp tục được dùng khi mở phiên học mới hoặc khởi động lại ứng dụng. Ứng dụng không đặt thời hạn riêng cho khóa; khóa vẫn cần còn hiệu lực và còn hạn mức từ Google. Chỉ chủ ứng dụng cấu hình Secrets; người học vào trang và dùng gia sư trực tiếp. Nếu chưa có khóa, chức năng chat tạm khóa với thông báo chung, không hiển thị cấu hình hay yêu cầu học sinh nhập khóa.

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Hoặc sau khi kích hoạt môi trường ảo:

```sh
streamlit run app.py
```

Mở địa chỉ Streamlit in ra, mặc định [localhost:8501](http://localhost:8501). Nếu máy này không có lệnh `python` trong PATH, hãy cài Python 3.11+ hoặc dùng đường dẫn đầy đủ tới Python đã có.

Trên macOS/Linux: tạo môi trường bằng `python3 -m venv .venv`, sau đó dùng `.venv/bin/python -m pip install --upgrade -r requirements.txt` và `.venv/bin/python -m streamlit run app.py`.

Khi có `DEEPSEEK_API_KEY`, ứng dụng ưu tiên gọi **`deepseek-flash`** qua API chính thức của DeepSeek (`https://api.deepseek.com/chat/completions`, bật `response_format: json_object` và tắt thinking để trả JSON ổn định, nhanh qua `httpx`). Nếu gặp lỗi `503`, `429` (hoặc `404`), yêu cầu được đẩy ngay sang các nhánh dự phòng đã cấu hình khóa: dòng **Qwen trên Groq (`qwen/qwen3.8-27b` → `qwen/qwen3-32b`)** rồi đến chuỗi **Gemini (`gemini-4-hydrogen` (`thinking_level: LOW`) → `gemini-3.8-flash` → `gemini-3.5-flash-lite`)**. Nếu chỉ cấu hình `GROQ_API_KEY` hoặc `GEMINI_API_KEY`, ứng dụng chạy trực tiếp từ nhánh có khóa đó. Các cấu hình cũ `gemini-2.5-flash`, `gemini-3.5-flash-lite` và `gemini-3.8-flash` (kể cả tiền tố `models/`) tự chuyển sang `gemini-4-hydrogen` cho nhánh Gemini. SDK Gemini sử dụng `from google import genai` (`google-genai 3.7.0`, `streamlit 1.68.0`).

Tham khảo: [Google: Gemini 3.5 Flash-Lite](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite). Yêu cầu API giữ tham số lấy mẫu mặc định, không gửi `temperature`, `top_p`, `top_k` tùy chỉnh; quy tắc sư phạm và JSON Schema vẫn được giữ.

## Cách sử dụng

1. Chọn trình độ và **chủ đề bài viết**. Danh sách chỉ hiện tên chủ đề tiếng Việt, chẳng hạn Trường học, Bạn bè, Quê hương. Có 5 chủ đề tự do và 7 chủ đề giáo trình từ bài 3 đến bài 9. Với chủ đề giáo trình, chọn thêm **Tiểu bài 1 hoặc 2** để xem đúng mục tiêu, mẫu ngữ pháp và bốn từ khởi động.
2. Chọn **Dạng bài: Đoạn văn hoặc Bài văn nhiều đoạn**. Có thể chia sẻ ý tưởng bằng tiếng Việt, viết từng ý, nhiều câu hoặc gửi cả bản nháp. Câu hỏi tiếp theo dựa trên nội dung học sinh vừa chia sẻ, không theo danh sách cố định. Mục **Mạch ý của bạn** lưu dàn ý từ các ý học sinh thực sự nêu.
3. Tiếp tục phát triển ý, ví dụ, lý do, cảm nhận và cách kết bài phù hợp. Gõ **ghép bài** khi muốn sắp xếp, **viết tiếp** để bổ sung. Không bắt buộc số câu hay từ nối; gia sư góp ý về ý chính, chi tiết hỗ trợ và mạch lạc. Có thể giữ câu hỏi, đề nghị hoặc mệnh lệnh theo tiểu bài.
4. Xem hoặc chỉnh đề ở **Câu hỏi / Đề bài**, mỗi câu hỏi trên một dòng; đổi đề mở phiên mới. Gõ **chấm bài** để đánh giá bản gốc hiện tại, hoặc **Chấm bài:** kèm toàn bộ bài mới. Gia sư kiểm tra phù hợp đề trước, chỉ chấm tiếp khi đúng đề. Vẫn được chỉnh sửa sau đó; đánh giá cũ được bỏ khi bản viết thay đổi để có thể chấm lại.
5. Khi gửi bản thay toàn bài, bắt đầu bằng **Bản mới:** hoặc **Sửa toàn bài:** để tránh nối lặp bản cũ. Giữ dòng trống giữa các đoạn; ngắt đoạn được lưu trong bản nháp và Word. Tải `.docx` ở cột phải, kể cả phiếu tạm trước khi chấm (không có điểm/bài tham khảo giả).

Đổi chủ đề, tiểu bài, trình độ, dạng bài, đề bài hoặc bấm **Bắt đầu lại phiên học mới** sẽ xóa nội dung phiên hiện tại. Bài học giữ trong `st.session_state`, không có cơ sở dữ liệu. Tải Word để giữ bài trước khi đóng hoặc làm mới phiên. Nội dung bài gửi tới Google Gemini khi học sinh nhắn; các lượt gọi sử dụng khóa và hạn mức của chủ ứng dụng. Lệnh điều hướng thuần túy như ghép bài/viết tiếp được xử lý tại ứng dụng.

## Rubric giáo viên — tối đa 5 điểm

Đề bài được lưu cố định trong phiên và đưa vào mỗi lần nhận xét; câu hỏi gợi mở trong hội thoại không thay đổi đề. Bài thực sự không trả lời đề sẽ **Dừng chấm**, có lý do, không gán điểm 0, không sửa bài hay tạo bản tham khảo. Bản nháp trước đó được giữ nguyên. Bài đúng chủ đề nhưng còn ít ý được chấm tiếp và phản ánh vào điểm nội dung.

| Mục | Quy tắc |
| --- | --- |
| Nội dung /2 | Rất phong phú: 2, có ít nhất 3 ý phân biệt phù hợp cho mỗi câu hỏi; phong phú: 0,8–1,2; không phong phú lắm: 0,3–0,7; không phong phú: 0–0,2. Mỗi ý phải có trích dẫn trong bài gốc. Ba ý không phải ba câu. |
| Liên kết /1 | Mạch lạc và ít nhất 90% lần dùng liên từ tự nhiên, đúng logic: 1; có liên từ nhưng chỉ đạt trung bình: 0,5; không có liên từ: 0. Tính theo số lần dùng, bao gồm cả lần dùng sai. |
| Độ chính xác /2 | Khởi đầu 2; trừ 0,1 mỗi vị trí lỗi từ vựng/chính tả/giãn chữ; trừ 0,2 mỗi lỗi ngữ pháp/tiểu từ/chia đuôi/sai ngữ cảnh. Một từ sai không trừ theo số ký tự. Cùng lỗi lặp ở vị trí khác tính riêng; vị trí trùng nhau chỉ trừ một lần, ưu tiên mức cao hơn. Điểm thấp nhất 0. |

Theo yêu cầu nâng điểm nội dung, mức rất phong phú được đổi từ 1,5 thành 2; các khoảng điểm nội dung còn lại giữ nguyên. Các phiên đã chấm mức rất phong phú 1,5 được tính lại thành 2 khi nạp mã mới, giữ bài viết. Giao diện và Word đều dùng tổng /5.

AI phân tích nội dung, tính phù hợp và các lỗi có căn cứ; Python kiểm tra trích dẫn, giới hạn điểm, số ý, tỷ lệ liên từ và tính điểm trừ/tổng bằng số thập phân. Mỗi điểm có nhận xét và chi tiết trừ để giáo viên kiểm tra lại. Đây vẫn là đánh giá của mô hình về ngôn ngữ và nội dung, không bảo đảm mọi nhận định đúng. Điểm thang /100 của phiên cũ được bỏ khi nâng cấp, giữ bài để chấm lại theo rubric mới.

Bài gốc được đánh dấu ngay sau mỗi lượt nhận xét, trước cả khi yêu cầu chấm: **đỏ** cho đúng vị trí lỗi ngôn ngữ cụ thể, **xanh lá** cho điểm làm tốt thực sự nổi bật (tối đa 1–2 mục, có thể 0 mục), **cam** cho cấu trúc/từ vựng vượt cấp TOPIK 3+ dùng đúng ngữ pháp, **vàng** cho câu nghi vấn AI có căn cứ. Lỗi lủng củng, lặp cấu trúc và mâu thuẫn logic ngữ nghĩa (ví dụ dùng sai quan hệ nhân–quả thay cho tương phản) được phân tích trực tiếp trong phần Nhận xét chung (`Độ mạch lạc & liên kết`), không tô màu lên văn bản gốc. Bản đã sửa hiển thị riêng. Khi các dấu lồng nhau, màu lỗi/phạm vi ưu tiên và gạch chân vàng giữ dấu nghi vấn AI. Cùng quy tắc màu được dùng trong Word, luôn giữ nguyên bài gốc và ngắt đoạn.

Phần trình độ tách riêng với lỗi đúng/sai: cấu trúc nâng cao nhưng dùng đúng không tự bị trừ điểm. Gia sư phân tích từ vựng và ngữ pháp trong bài gốc, giải thích phạm vi và gợi ý cách diễn đạt đơn giản hơn. Ngữ pháp Sơ cấp 2 chưa học ở buổi đang chọn được ghi rõ là chưa thuộc phạm vi buổi học, không gọi là vượt Sơ cấp nói chung. Bộ đối chiếu có một số mẫu ngữ pháp ngoài phạm vi hỗ trợ và 5 gốc từ đã kiểm tra nguồn: 섭취, 향상, 미각, 영양소, 탄수화물. Phân cấp từ được đối chiếu từ [NIKL, 한국어 교육 어휘 내용 개발 (4단계), phụ lục](https://www.korean.go.kr/common/download.do?c_file_name=5e2f0471-a53f-46f0-a0ab-dde253ac0241_1.pdf&file_path=reportData&o_file_name=%ED%95%9C%EA%B5%AD%EC%96%B4%20%EA%B5%90%EC%9C%A1%20%EC%96%B4%ED%9C%98%20%EB%82%B4%EC%9A%A9%20%EA%B0%9C%EB%B0%9C%284%EB%8B%A8%EA%B3%84%29_%EB%B6%80%EB%A1%9D.pdf). Đây không phải bộ phân loại toàn bộ từ vựng TOPIK; các nhận xét khác được ghi là ước lượng của gia sư AI để đối chiếu giáo trình. Các gợi ý/bài sửa của gia sư vẫn bị kiểm tra để tránh đưa lại phần nâng cao vào ví dụ.

Vàng chỉ dành cho **câu nghi vấn có căn cứ cụ thể**. Căn cứ được hỗ trợ: câu dài trùng phần mới của bài tham khảo gia sư trong phiên, lời học sinh tự khai dùng AI, dấu vết xưng hô rõ của công cụ AI. Các dấu vết và nguồn trùng đã biết cũng được tìm trực tiếp khi mô hình bỏ sót. Ứng dụng loại bỏ trích dẫn không tồn tại, trích đoạn chưa phải cả câu, câu ngắn thông dụng và câu chỉ là bài học sinh được gia sư sửa; không biến lời phủ nhận hoặc câu hỏi về dùng AI thành lời tự khai. Văn hay, ít lỗi hay trình độ cao không đủ để đánh dấu. Bài do AI viết ngoài ứng dụng, kể cả trong cuộc chat khác, không tự nằm trong nguồn đối chiếu của phiên web.

Màu vàng **không xác nhận tác giả, không tự trừ điểm**; không có câu vàng cũng không xác nhận bài do người viết. Tính năng không thể phát hiện mọi văn bản do công cụ AI bên ngoài tạo ra. Giáo viên cần trao đổi với học sinh; hạn chế và nguy cơ đánh dấu nhầm của công cụ nhận diện AI được nêu trong [hướng dẫn của TEQSA](https://www.teqsa.gov.au/guides-resources/protecting-academic-integrity/academic-integrity-toolkit/risks-academic-integrity-ai/detecting-plagiarism-ai-generated-text-student-assessments-and-securing-take-home-written-assessments).

## Triển khai từ GitHub

Ứng dụng chạy trên **Streamlit Community Cloud**, kết nối với kho GitHub chứa mã nguồn. GitHub Pages không chạy máy chủ Python/Streamlit.

1. Đẩy mã nguồn lên kho GitHub, nhánh `main`. Không đẩy `.env`, `.streamlit/secrets.toml`, `.venv` hoặc `.qa` (đã có quy tắc bỏ qua).
2. Đăng nhập [Streamlit Community Cloud](https://share.streamlit.io/), chọn **Create app** rồi **Yup, I have an app**.
3. Chọn kho GitHub của ứng dụng, nhánh `main`, file chạy `app.py`.
4. Trong **Advanced settings**, chọn **Python 3.12 hoặc 3.14** (đều có kiểm thử). Dùng Pydantic từ 2.12 để hỗ trợ Python 3.14. Điền `GEMINI_API_KEY` và `GEMINI_MODEL` vào Secrets theo `.streamlit/secrets.toml.example`; không dán khóa thật vào mã nguồn. Có thể cập nhật sau trong **App settings → Secrets**. Học sinh không cần nhập khóa. Các khóa ở cấp gốc của Secrets được Streamlit đưa vào biến môi trường; ứng dụng cũng hỗ trợ đọc trực tiếp `st.secrets`.
5. Chọn địa chỉ ứng dụng nếu muốn, rồi bấm **Deploy**. Các lần đẩy mã mới lên nhánh `main` sẽ cập nhật ứng dụng.

Quy trình GitHub Actions trong `.github/workflows/tests.yml` tự chạy bộ kiểm thử khi đẩy mã lên `main` hoặc mở pull request.

Hướng dẫn chính thức: [Deploy an app](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy), [Secrets management](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management).

## Khi gia sư chưa sẵn sàng

Nếu ô chat bị khóa ngay khi mở trang, máy chủ chưa đọc được khóa. Chủ ứng dụng kiểm tra tên `DEEPSEEK_API_KEY` (hoặc `GROQ_API_KEY` / `GEMINI_API_KEY`) và cú pháp TOML trong **App settings → Secrets**.

Nếu đã gửi được tin nhắn nhưng gặp lỗi, xem mã hỗ trợ trong thông báo:

| Mã | Nhóm nguyên nhân | Việc chủ ứng dụng cần kiểm tra |
| --- | --- | --- |
| G401 | Xác thực dịch vụ không thành công | Khóa còn hiệu lực, đúng loại và được lưu chính xác |
| G403 | Không có quyền truy cập | Quyền của khóa, dự án Google và các giới hạn API |
| G404 | Không tìm thấy mô hình/tài nguyên | `GEMINI_MODEL` và các mô hình được phép dùng trong dự án |
| G400 | Yêu cầu bị từ chối | Cấu hình khóa, tên mô hình và tính năng Structured Output |
| G429 | Hết hạn mức hoặc quá nhiều lượt gọi | Ứng dụng đã tự chuyển sang các mô hình dự phòng; nếu cả chuỗi đều hết hạn mức, kiểm tra quota dự án |
| G503 | Dịch vụ AI tạm quá tải hoặc gián đoạn | Ứng dụng đã đẩy ngay sang các mô hình dự phòng; chờ một lúc rồi gửi lại bài, không cần thay khóa chỉ vì mã này |
| R001 | Dữ liệu nhận xét chưa xử lý được trong ứng dụng | Bản nháp giữ nguyên, nội dung chưa gửi được giữ để sao chép thử lại; chỉ báo mã hỗ trợ |

Khi một mô hình trả về lỗi `503` hoặc `429`, ứng dụng lập tức đẩy yêu cầu sang mô hình ưu tiên kế tiếp trong chuỗi (**DeepSeek Flash: `deepseek-flash`** → **Qwen trên Groq: `qwen/qwen3.8-27b` → `qwen/qwen3-32b`** → **`gemini-4-hydrogen` (Low) → `gemini-3.8-flash` → `gemini-3.5-flash-lite`**) mà không chờ chậm, giữ nguyên bài viết và JSON Schema. Với lỗi máy chủ tạm thời `500`, `502`, `504`, ứng dụng tự thử lại tối đa hai lần (ba lần gửi), chờ khoảng 1 rồi 2 giây kèm độ lệch ngẫu nhiên nhỏ trên cùng mô hình. Không cập nhật phiên học cho đến khi nhận phản hồi hợp lệ; không thử lại hoặc đổi mô hình khi gặp `400`, `401`, `403`. Nếu tất cả đều lỗi, bản nháp và nội dung chưa gửi được giữ để sao chép gửi lại.

Log máy chủ chỉ ghi mã HTTP, số lần thử lại hoặc tên mô hình công khai khi chuyển dự phòng (hoặc thông báo cố định `R001`), không ghi khóa, URL yêu cầu, bài viết hoặc exception thô. Retry mặc định của SDK được tắt để tránh log thông báo lỗi thô; ứng dụng quản lý retry và chuyển mô hình có kiểm soát. Khi cần hỗ trợ, chỉ chia sẻ mã lỗi; không gửi khóa hoặc ảnh chụp nội dung Secrets.

Streamlit có thể nạp lại các mô-đun trong khi phiên học vẫn giữ dữ liệu cũ. Hai lớp Pydantic cùng tên trước/sau reload có danh tính Python khác nhau, làm dữ liệu lồng trong `WritingReview` bị từ chối với `model_type`. Trước khi tạo bản nhận xét, ứng dụng chuyển các model lồng sang dict/list thuần rồi kiểm tra lại đầy đủ theo schema hiện tại. Không dùng `model_construct` để bỏ validation và không xóa bài để xử lý lỗi. Nếu dữ liệu vẫn không hợp lệ tại bước cập nhật phiên, giao diện trả `R001`, giữ bản nháp/nội dung gửi và không hiển thị traceback chứa dữ liệu.

Nếu `gemini-4-hydrogen` trả `404` ngay từ đầu ở nhánh Gemini, ứng dụng giữ đúng lựa chọn và trả `G404` để chủ ứng dụng kiểm tra quyền truy cập; không tự đổi sang mô hình khác. Với một tên mô hình tùy chỉnh khác bị lỗi `404` ngay từ đầu, ứng dụng đọc tối đa 200 mục từ `models.list` bằng chính khóa máy chủ, chỉ khôi phục sang `gemini-4-hydrogen` nếu API xác nhận mô hình này có trong danh sách và hỗ trợ `generateContent`. Chỉ thử khôi phục một lần, giữ nguyên bài viết và JSON Schema; không đổi mô hình khi gặp `401`, `403`. Dòng log chuyển mô hình chỉ ghi tên mô hình công khai, không ghi khóa.

## Chủ đề theo giáo trình

Mỗi bài có hai tiểu bài riêng với bốn câu hỏi gợi ý ban đầu, bốn từ vựng khởi động và checklist ngữ pháp đúng phạm vi. Câu hỏi là nguồn gợi ý khi bí ý, không phải giới hạn số lượt hoặc số ý của bài. Tiêu đề và mục tiêu gốc tiếng Hàn được giữ lại; mục tiêu có bản dịch tiếng Việt. Các mẫu có ký hiệu ¹/² được phân biệt theo cách dùng trong từng tiểu bài.

| Bài | Chủ đề | Tiểu bài 1 | Tiểu bài 2 |
| --- | --- | --- | --- |
| 3 | Trường học — 학교 | 도서관이 어디에 있습니까? | 교실이 작습니다 |
| 4 | Bạn bè — 친구 | 유키 씨가 일본에서 왔습니다 | 유키 씨가 집에서 음악을 듣습니다 |
| 5 | Quê hương — 고향 | 저는 고향에 가고 싶습니다 | 경복궁은 조용하고 아름답습니다 |
| 6 | Sinh hoạt ở trường — 학교생활 | 저는 오전에 한국어를 공부합니다 | 의자에 앉으십시오 |
| 7 | Ẩm thực — 음식 | 저는 한식을 좋아합니다 | 몇 인분 주문할까요? |
| 8 | Sinh hoạt hằng ngày — 하루 생활 | 저는 내일 바쁘지 않아요 | 저는 아침을 먹고 학교에 가요 |
| 9 | Cuối tuần — 주말 | 저는 주말에 친구들과 같이 농구를 해요 | 저는 집에서 쉴 거예요 |

Bài 3–7 luyện các mẫu trang trọng của giáo trình; bài 8–9 luyện đuôi `해요`. Checklist có 2–3 mục tiêu tùy tiểu bài, gồm cả quy tắc chia thân từ có 받침 `ㄹ`, `ㄷ`, `ㅂ` khi xuất hiện trong bài. Các mục tiêu của tiểu bài được giữ ở cả hai lựa chọn trình độ; gia sư điều chỉnh độ dài và lời giải thích theo cấp học. Phiếu Word ghi rõ bài, tiểu bài và mục tiêu để học sinh ôn lại đúng nội dung.

Năm chủ đề tự do vẫn có sẵn: Giới thiệu bản thân, Cuối tuần của tôi, Gia đình, Món ăn yêu thích, Kế hoạch tương lai.

## Cấu trúc

```text
app.py                  Giao diện hai cột 55/45, chat, tabs, cấu hình phiên
settings.py             Chỉ đọc cấu hình khóa riêng trên máy chủ, không nhận khóa từ UI
styles.css              Giao diện sáng, tông xanh ngọc, hỗ trợ màn hình nhỏ
topics.py               5 chủ đề tự do, 7 bài giáo trình với 14 tiểu bài
prompts.py              Khóa Sơ cấp, hướng dẫn sư phạm, ngữ cảnh hội thoại
models.py               Pydantic JSON Schema cho phản hồi AI
assessment.py           Kiểm tra căn cứ và tính rubric 5 điểm
authorship.py           Lọc câu nghi vấn theo căn cứ, không xác nhận tác giả
level_review.py         Đối chiếu một số mẫu/từ đã biết và nhận xét trình độ có trích dẫn
gemini_service.py       DeepSeek Flash, Groq Qwen và Gemini, timeout, kiểm tra dữ liệu, xử lý lỗi
workflow.py             State machine, bản nháp, checklist và sổ tay
rendering.py            Diff an toàn, đếm ký tự Unicode
exporter.py             Xuất Word bằng python-docx trong bộ nhớ
requirements.txt        Thư viện ứng dụng
.env.example            Cấu hình mẫu, không chứa khóa thật
.streamlit/config.toml  Theme và cấu hình Streamlit
tests/                  Kiểm thử state machine, SDK, UI và xuất Word
```

## Quy tắc triển khai

- Python sở hữu trạng thái: số câu không quyết định giai đoạn; `next_stage` không tự chuyển sang ghép/chấm bài. Học sinh chủ động yêu cầu ghép bài hoặc chấm bài và có thể quay lại phát triển bài sau khi tổng kết.
- `TutorResponse` có các trường phản hồi, lỗi, ngữ pháp, từ vựng và điểm có cấu trúc. `next_question`, `outline`, `ready_to_compose`, `readiness_reason` hỗ trợ phát triển ý; `draft_action` phân biệt thêm ý, sửa phần cuối và thay toàn bài. Mỗi ý trong dàn ý cần trích dẫn có thật từ lời/bài học sinh; ứng dụng loại bỏ ý không có căn cứ này.
- Kiểm tra đúng đề trước; sai đề dừng chấm, không cho điểm. Nội dung /2, liên kết /1, độ chính xác /2, tổng /5. Chấm bài gốc học sinh gửi; lưu riêng bản gốc, bản đã sửa và đoạn tham khảo.
- Checklist cần cả xác nhận của AI về cách dùng đúng và bằng chứng dạng ngữ pháp trong câu gốc lẫn câu sửa. Không tính cấu trúc do gia sư tự thêm.
- Các dấu đỏ/cam/vàng được dựng từ vị trí nguyên văn đã kiểm tra và escape HTML, giữ cả dấu lồng nhau; không hiển thị HTML tô màu do mô hình cung cấp.
- System prompt giới hạn ngữ pháp/từ vựng TOPIK I trong bài sửa/ví dụ, đồng thời phân tích trình độ của bài gốc. Lớp đối chiếu xác định một số mẫu và gốc từ đã biết; việc đánh giá phần còn lại vẫn phụ thuộc mô hình và giáo trình, không phải bộ phân loại toàn bộ từ vựng TOPIK.
- Với bài giáo trình, prompt nhận đúng mục tiêu và ngữ pháp của tiểu bài đang chọn. Gia sư giữ kiểu câu hỏi, mệnh lệnh, đề nghị và đuôi câu phù hợp bài học, không tự đổi tất cả sang câu kể `해요`.
- Thiếu khóa, hết quota, lỗi mạng, JSON hỏng hoặc thiếu nội dung chấm điểm đều có thông báo tiếng Việt. Lỗi cấu hình/xác thực không hiển thị khóa, lỗi HTTP thô hay chỉ dẫn cấu hình máy chủ cho học sinh. Không thay đổi bản nháp khi gọi API thất bại; giữ lại nội dung chưa gửi để sao chép thử lại.
- Phiếu Word đặt font Latin `Times New Roman`, font Đông Á `Malgun Gothic` và ngôn ngữ `vi-VN`/`ko-KR`. Cài font hỗ trợ Hangul trên máy mở tài liệu; Word có thể dùng font thay thế nếu thiếu `Malgun Gothic`.

Tài liệu tích hợp: [Google GenAI Python SDK](https://github.com/googleapis/python-genai), [Gemini Structured Output](https://ai.google.dev/gemini-api/docs/structured-output), [Streamlit chat input](https://docs.streamlit.io/develop/api-reference/chat/st.chat_input).

## Kiểm thử

Không cần API Key thật, không gọi dịch vụ có tính phí:

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

Kiểm thử HTTP giả lập đi qua **SDK Google GenAI thật**, xác nhận schema và parse JSON; kiểm thử giao diện dùng `streamlit.testing.v1.AppTest` để đi qua luồng viết, tải phiếu, reset và khôi phục sau lỗi. Kiểm thử viết mở gồm hơn bốn lượt, nhiều câu/đoạn trong một lượt, câu hỏi theo ý học sinh, dàn ý có căn cứ, ghép bài sớm, chấm theo yêu cầu và sửa sau khi chấm. Kiểm thử Word mở lại file với `python-docx`, đối chiếu dữ liệu, ngắt đoạn và font OOXML. Chất lượng câu trả lời thực tế cần kiểm tra thêm với khóa Gemini của bạn.

CI chạy cùng bộ kiểm thử trên Python 3.12 và 3.14. Hồi quy nạp lại model tạo một bản mô-đun độc lập để kiểm tra cả lỗi ngôn ngữ, cảnh báo trình độ và nghi vấn AI; kiểm thử xác nhận dữ liệu sai vẫn bị chặn sau chuẩn hóa, phiên cũ giữ được bài và lỗi xử lý cục bộ không làm sập trang hay ghi dữ liệu nhạy cảm vào log.

Bộ kiểm thử bao gồm toàn bộ 14 tiểu bài, 28 ngữ cảnh theo hai trình độ và cơ chế khóa riêng trên máy chủ: không có ô nhập khóa, không lưu khóa trong phiên học/Word, không cho khóa cũ trong phiên ghi đè khóa chủ ứng dụng, và không lộ khóa qua thông báo lỗi. Các nguồn `.env`, biến môi trường và Streamlit Secrets đều có kiểm thử. Bố cục hai cột đã được kiểm tra trên trình duyệt ở màn hình rộng, màn hình hẹp; bộ chọn bài 3 và tiểu bài 1 đã được xác nhận trực tiếp trên trình duyệt, toàn bộ 14 tiểu bài được kiểm tra bằng AppTest. Môi trường hiện tại không có LibreOffice để render phiếu Word thành từng trang, nên bố cục phân trang của `.docx` chưa được kiểm tra trực quan.
