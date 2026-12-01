# AlphaMini Studio — nghiên cứu và tích hợp thử nghiệm MCP (04/11/2026)

## Kết luận

**Nên xây MCP Server riêng cho AlphaMini Studio và chạy trên máy tính Windows hiện có, làm adapter cho bridge HTTP/SDK đang chạy.** Không cài MCP lên Android của robot, không cần root, không thay firmware. Robot kết nối Wi-Fi/LAN tới worker Python như trước; MCP chỉ cấp cho AI host một bộ công cụ có schema rõ ràng.

Sơ đồ:

```text
ChatGPT / Claude / IDE / agent hỗ trợ MCP
    │ (local stdio; sau này Secure MCP Tunnel / HTTPS + OAuth)
    ▼
AlphaMini MCP sidecar (backend/alphamini_mcp.py)
    │ loopback HTTP, PIN cookie nếu bridge yêu cầu
    ▼
AlphaMini Studio bridge :8765
    │ hiện có: auth, robot inventory, multi-worker, shared action FIFO
    ▼
Windows SDK workers → UBTECH alphamini 1.2.0 → Robot Alpha Mini (LAN)
```

**Cách khác — Mini làm MCP client:** có thể định tuyến lệnh nói qua ASR → agent → MCP client → các server khác (Google Calendar, tài liệu DNTU...) → TTS robot. Đây là giai đoạn sau, không nên nhầm với việc mở robot cho AI host điều khiển. Chỉ thêm MCP server không làm Mini tự có suy luận AI/ASR.

## Cơ sở kỹ thuật đã kiểm tra

- Backend `backend/bridge.py` chạy HTTP `:8765`, bắt buộc cookie session nếu `ALPHA_MINI_CONTROL_PIN` được cấu hình (`/api/auth/login`, `/api/auth/session`). Phiên ở bộ nhớ server, có TTL. **MCP phải xử lý session riêng; không gửi PIN qua tên/đối số tool.**
- `GET /api/robots` kiểm tra robot; `GET /api/status` lấy trạng thái; `GET /api/robots/actions` tải danh sách action SDK đã xác minh; `GET /api/robots/queues` lấy hàng chờ chung; có GET camera/volume theo robot.
- `POST /api/robots/broadcast` là đường đi chung cho TTS, action và di chuyển; yêu cầu `robot_ids` rõ ràng. **Nếu mảng trống, bridge có thể tự chọn tất cả robot đang kết nối.** Không bao giờ để MCP tự mặc định mảng trống ngoại trừ tool dừng *toàn fleet* được đặt tên rõ.
- Lệnh action được xếp vào shared FIFO và có thể trả `queued=true` trước khi robot thực hiện. HTTP 200 hoặc `sent=1` xác nhận xếp hàng/chấp nhận, **không chứng minh robot đã hoàn thành**.
- `stop_current_action` ở bridge áp dụng tới action hiện tại của **fleet**, không phải dừng riêng một robot. Tool phải nêu rõ phạm vi này.
- Worker quản lý camera; ảnh JPEG thật có chế độ xác minh trước khi UI báo LIVE. Không công bố ảnh camera/micro ngoài hệ thống mà không có chính sách quyền riêng tư.
- `requirements.txt` hiện dùng `alphamini==1.2.0`; **MCP là dependency tùy chọn, không nên ghép vào quy trình chạy bridge để tránh ảnh hưởng giao diện hiện tại.**

## Đánh giá các phương án

| Phương án | Độ phù hợp | Nhận định |
| --- | --- | --- |
| MCP Python SDK + adapter bridge hiện hữu | Rất cao | Tận dụng auth, catalog, queue, fleet; không có kết nối SDK thứ hai. **Chọn.** |
| MCP trực tiếp gọi SDK `mini_sdk` từ một process mới | Thấp | Cạnh tranh socket SDK, phá shared queue và quyền kiểm soát tập trung. |
| ROS-MCP (robotmcp/ros-mcp-server, wise-vision/ros2_mcp) | Thấp ở hiện trạng | Dành cho robot có ROS/ROS2; AlphaMini Studio hiện không cần ROS. Dùng để tham khảo mô hình, không bê nguyên. |
| Cài MCP Server vào Android của AlphaMini | Thấp | Phức tạp bảo trì, mạng và quyền chạy nền; không đem lại lợi thế so với sidecar PC. |
| MCP Client trong hệ thống voice assistant | Cao, nhưng giai đoạn 2 | Cho Mini truy cập dịch vụ bên ngoài khi có policy/ASR/tool routing ổn định. |

## POC đã thêm vào workspace — chưa đụng robot thật

- File: `backend/alphamini_mcp.py`, transport mặc định **stdio**.
- **Chế độ mặc định chỉ đọc** gồm: `list_robots`, `get_system_status`, `list_robot_actions`, `get_fleet_queue`.
- Khi người vận hành đặt **đồng thời** `ALPHA_MINI_MCP_ENABLE_CONTROL=1` và allowlist `ALPHA_MINI_MCP_ALLOWED_ROBOT_IDS=...` **trước khi mở MCP**, mới công bố `robot_say` và `robot_play_action`. Tool write có `confirm=true`, kiểm tra robot trong allowlist và online, action từ catalog; không có chế độ ra lệnh tất cả robot ngầm định. Chỉ công bố `robot_stop_current_fleet_action` nếu bật thêm `ALPHA_MINI_MCP_ENABLE_FLEET_STOP=1` vì tác động nhiều robot. Bắt buộc xác nhận trực tiếp ở MCP host và cần chính sách duyệt lệnh **server-side** trước khi triển khai rộng: `confirm=true` chỉ là đối số do client truyền, **không tự chứng minh người thật đã đồng ý**.
- `robot_move_one_step` chỉ được đăng ký nếu bật **cả** `ALPHA_MINI_MCP_ENABLE_CONTROL=1` và `ALPHA_MINI_MCP_ENABLE_MOVEMENT=1` kèm allowlist robot; chỉ một bước SDK (quãng đường thực phải xác minh), allowlist bốn hướng, tốc độ lệnh tối đa 1 giây/ghi.
- Bridge URL mặc định `http://127.0.0.1:8765`, chỉ cho phép loopback; PIN qua biến môi trường `ALPHA_MINI_MCP_PIN`. Không tạo endpoint công khai và không tự khởi động cùng Web.
- Máy chưa khai báo PIN cho MCP nên các tool đọc yêu cầu xác thực sẽ trả thông báo cấu hình PIN. **Không** lấy PIN từ cấu hình sản phẩm để tự đăng nhập.
- Các tool có nguy cơ phải bật bằng biến môi trường và chạy lại MCP process; không có lệnh tự gán env qua mô hình.
- Các tool chưa có kiểm tra liên quan đến camera ảnh/mic, cập nhật Wi-Fi, tải tập tin, điều chỉnh âm lượng, fleet movement; triển khai theo từng lớp quyền riêng.

## Chạy ở máy Windows

Sử dụng **một Python riêng có gói MCP** và bản venv có SDK MCP; không làm thay đổi venv của bridge. Một ví dụ lệnh PowerShell:

```powershell
# Chạy từ thư mục alphamini-web
python -m pip install -r requirements-mcp.txt  # v1.29.0 đã kiểm tra
# Lấy mã PIN của riêng bạn từ nơi lưu bí mật, không viết vào source hoặc git.
$env:ALPHA_MINI_MCP_PIN = "<PIN_CONTROL_CUA_BAN>"
python backend/alphamini_mcp.py
```

Mở trực tiếp bằng terminal sẽ có vẻ không chạy/không in gì: stdio server đang đợi MCP client gửi yêu cầu. Thực tế phải cấu hình **host MCP** để chạy `python` kèm đường dẫn tuyệt đối đến `backend/alphamini_mcp.py`. Nếu cần gọi action vật lý, người vận hành chủ động đặt biến môi trường **control và allowed robot IDs** và bật duyệt trước khi host gọi tool; **không bật mặc định**. Để cho phép stop action trên toàn fleet cần bật thêm `ALPHA_MINI_MCP_ENABLE_FLEET_STOP=1`. Không đưa PIN/khóa vào git hoặc tool args.

**Quan trọng:** ChatGPT web không tự truy cập `127.0.0.1` trên PC. Theo tài liệu OpenAI hiện hành, ChatGPT kết nối MCP bằng endpoint HTTPS từ xa hoặc Secure MCP Tunnel (chỉ trên gói/workspace đủ điều kiện). Không expose cổng bridge `:8765` ra Internet và không dùng tunnel công khai chưa có auth/OAuth, quyền theo người dùng, nhật ký và xác nhận tác vụ. Có thể thử stdio trước bằng MCP Inspector/desktop host hỗ trợ; tích hợp ChatGPT thông qua tunnel an toàn ở bước kế tiếp.

## Lộ trình đề xuất

1. **Quan sát (P0, đã có POC):** danh sách robot, trạng thái SDK và hàng chờ; test MCP protocol local, fail closed nếu chưa cấu hình PIN. Đối chiếu với Web.
2. **Lệnh có kiểm soát (P1, mã POC có opt-in):** TTS/action từng robot, allowlist từ SDK, audit log, giới hạn tốc độ, xác nhận của người dùng **không thể giả mạo bằng lời của model**, phân quyền vật lý tại server.
3. **Kịch bản lớp học (P2):** tool composite `teach_vocabulary`, `start_listening_test`, `robot_group_action` với hàng chờ/cancel và giới hạn thời gian; nhất quán với thao tác từ Web và phím tắt.
4. **Camera/ASR & context (P3):** chỉ expose camera snapshot khi robot có frame JPEG xác minh + chính sách chấp thuận; ASR đẩy text kết quả có kiểm soát, hạn chế lưu trữ giọng nói/hình ảnh học sinh.
5. **MCP Client bên trong trợ lý thoại (P4):** định tuyến ý định từ ASR qua client MCP ra các nguồn dữ liệu/sản phẩm DNTU, tóm tắt và đọc bằng TTS; có allowlist dịch vụ và kiểm soát chi phí, timeout.
6. **ChatGPT remote (P5):** Secure MCP Tunnel hoặc HTTPS + OAuth phân quyền, audit, rate limit, allowlist robot, approval và ngắt khẩn cấp tại Web. Không mở bridge trực tiếp.

## Kiểm thử / giới hạn

- `python -m unittest tests.smoke.test_alphamini_mcp -v` kiểm tra mô phỏng API/SDK (8 test): mặc định 4 tool đọc, xác nhận, offline block, allowlist robot/action, fleet stop phải bật riêng, giới hạn di chuyển, throttle, lỗi `sent=0`, PIN retry.
- Đã kiểm tra handshake `initialize`, `tools/list`, `tools/call` qua **stdio thực** bằng MCP Python SDK **v1.29.0**: thấy đúng 4 read-only tools; gọi tool đọc khi thiếu PIN trả lỗi cần cấu hình, không truy cập thành công dữ liệu robot. Upstream đã có SDK **v2.3.0** nhưng môi trường thử cài bản v2 bị timeout, vì vậy POC pin bản v1 đã kiểm chứng; cần kiểm tra tương thích trước khi nâng lên v2.
- Chưa có phê duyệt lệnh vật lý bắt buộc do server thực hiện, chưa thực thi robot thật, chưa chạy tích hợp ChatGPT remote, chưa nối đường hội thoại giọng nói của Mini vào client MCP. MCP sidecar **chưa được đặt chạy tự động**; web vẫn chạy như trước.
- Luôn phân biệt: `accepted/queued` ≠ `completed`. Không retry write tự động khi timeout không rõ trạng thái.

## Nguồn tham khảo (kiểm tra 04/11/2026)

- Python SDK chính thức v2: https://py.sdk.modelcontextprotocol.io/
- MCP Python SDK transports: https://py.sdk.modelcontextprotocol.io/run/
- MCP tool spec 2026-07-28: https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/server/tools.mdx
- UBTECH AlphaMini SDK: https://docs.ubtrobot.com/alphamini/python-sdk-en/mini.mini_sdk.html
- UBTECH SDK package: https://pypi.org/project/alphamini/
- MCP Security OWASP: https://cheatsheetseries.owasp.org/cheatsheets/MCP_Security_Cheat_Sheet.html
- ChatGPT custom MCP: https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt
- Robot reference: https://github.com/robotmcp/ros-mcp-server and https://github.com/wise-vision/ros2_mcp
