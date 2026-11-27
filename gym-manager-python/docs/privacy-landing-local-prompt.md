# Prompt cho agent landing — tích hợp privacy trên local

Bạn làm việc tại `D:\TOOL_CT_GM`. Hãy nối và kiểm thử hai form landing với backend privacy đang chạy LOCAL. Lượt này chỉ chạy local, không deploy hoặc đổi cấu hình production.

## Đọc trước

- `D:\TOOL_CT_GM\AGENTS.md` (nếu có) và `project-context.txt`.
- `D:\TOOL_CT_GM\docs\privacy-release-handoff.md`.
- `D:\TOOL_VID\gym-manager-python\docs\privacy-backend-handoff.md`.
- `D:\TOOL_VID\gym-manager-python\docs\landing-contacts-api.md`.

Backend local: `http://127.0.0.1:8100`. Endpoint nhận form: `POST /api/integrations/landing/contacts`. DB preview SQLite riêng, không chứa dữ liệu khách production. Logic khóa giao dịch/restore đã được kiểm thử thêm trên MariaDB riêng; local này dùng để tích hợp giao diện/API, không thay bài kiểm thử MariaDB.

## Kết nối và secret

Browser gọi Express cùng origin; Express gọi backend bằng Bearer token. Đặt `MEMBER_API_URL=http://127.0.0.1:8100` trong cấu hình LOCAL của landing.

Token local là trường `GYM_LANDING_API_TOKEN` trong:
`D:\TOOL_VID\gym-manager-python\.local\privacy-preview\runtime.json`.

Đọc riêng trường đó bằng code và đưa vào secret `MEMBER_CONTACT_TOKEN` phía Express local. Không in cả file, token, mật khẩu, header Authorization ra tool output/chat/log; không commit, không nhúng JS/HTML/bundle. Không dùng token production. Nếu cần kiểm tra quản lý qua API/UI, dùng tài khoản local đã có trong hai trường `GYM_ADMIN_USERNAME`/`GYM_ADMIN_PASSWORD` của cùng file, đọc riêng bằng code, không tạo/reset tài khoản.

Bật `PRIVACY_RELEASE_ENABLED=true` **chỉ ở tiến trình/config local của landing** để kiểm thử UI. Không sửa `.env` dùng chung nếu không biết nó có dùng cho production hay không; ưu tiên file local được Git bỏ qua hoặc biến môi trường riêng khi khởi chạy. Cờ production vẫn false. Backend preview đang giữ enforcement false để hỗ trợ hợp đồng cũ; không chạy CLI enforce hoặc sửa backend/DB để đổi cờ.

## Hợp đồng bắt buộc

Giữ payload cũ và thêm:

```json
{
  "consent": {
    "noticeVersion": "2026-11-27.1",
    "consultation": true,
    "adultOrGuardian": true,
    "marketingZalo": false
  }
}
```

Consent phải có đúng 4 trường. Boolean thật; consultation/adultOrGuardian bắt buộc true. Marketing tùy chọn và mặc định không chọn. Không tự tick checkbox, không ép tất cả thành true, không bỏ consent khi upstream lỗi. Giữ đúng nội dung chính sách/version đã bàn giao; đổi văn bản cần phối hợp tăng version với backend.

- Popup tập thử: `source=trial_popup`, `service=unspecified`.
- Form liên hệ cuối trang: `source=contact_form`, mapping dịch vụ theo API spec.
- UUID `requestId` giữ nguyên khi retry cùng payload, kể cả consent. Khi người dùng thực sự sửa payload/lựa chọn, tạo UUID mới. Khóa double-click.
- Chỉ báo thành công khi upstream trả 200/201 và `ok=true`. Giữ dữ liệu khi lỗi; xử lý timeout/429/5xx theo hợp đồng. 401/409/422 không retry mù. 410 là receipt đã xóa/hết hạn: không tự đổi UUID để phát lại dữ liệu đã xóa.
- Có thể ghi nhận lựa chọn Zalo nhưng chưa được gửi tin. Marketing hiện chỉ pending_verification; không được diễn đạt là đã đăng ký nhận tin thành công hoặc đã xác minh chủ số.

## Công việc và nghiệm thu

1. Kiểm tra code hiện tại trước, giữ nguyên các thay đổi chưa commit của người dùng. Không sửa repo backend, không nối trực tiếp DB hoặc dùng router lead cũ ghi DB riêng.
2. Nối đủ hai form, giữ thiết kế/responsive/popup và kiểm tra validation cả browser/Express.
3. Chạy landing trên cổng local riêng, báo URL. Kiểm tra hai form thực sự gọi upstream 8100; không dùng mock thay cho toàn bộ nghiệm thu.
4. Dùng tên rõ ràng `[TEST LANDING LOCAL]` và dữ liệu giả. Kiểm tra cả marketing false/true, thiếu checkbox bắt buộc, consent sai kiểu/version, double-click, timeout/retry cùng UUID, cùng UUID đổi marketing bị 409. Trong chế độ chuyển tiếp, payload cũ không có consent vẫn được nhận dưới dạng legacy_unverified.
5. Kiểm tra bản ghi trong Danh sách liên hệ; API detail có `privacy` và `consentEvidence` dù UI quản lý hiện chưa hiển thị hết. Xác nhận policyHash/noticeVersion/server timestamp và marketingSendAllowed=false. Danh sách/chuông hiện polling khoảng 30 giây; khi nghiệm thu có thể tải lại hoặc kiểm tra API.
6. Nếu kiểm tra rút đồng ý, dùng workflow đã xác minh với tài khoản local theo backend handoff, rồi gửi lại cùng số để xác nhận không tự gỡ suppression. Không sửa trực tiếp DB. Không tạo gói tập/thanh toán thử.
7. Chạy test hiện có và Playwright theo AGENTS.md; kiểm tra mobile/tablet/desktop, checkbox/link chính sách, thông báo lỗi và secret không xuất hiện trong assets.
8. Ghi `D:\TOOL_CT_GM\docs\privacy-local-integration-report.md`: file sửa, URL local, kết quả mỗi form/test, phần còn thiếu, và xác nhận chưa đổi production. Không ghi secret hay dữ liệu khách thật.

Backend đang chạy để dùng tiếp; không dừng nó sau test của landing. Dừng các tiến trình test phụ do bạn mở. Nếu backend chưa chạy, báo rõ hoặc khởi động lại bằng `.venv\Scripts\python.exe tools/privacy/local_preview.py` từ repo backend, không dùng compose production, không đổi runtime.json hoặc xóa DB/journal để reset lỗi.

Chỉ sau nghiệm thu local/staging, xác nhận vận hành và một yêu cầu deploy riêng mới triển khai phối hợp: backend tương thích trước, landing production bật cờ sau, cuối cùng mới latch enforcement backend. Lượt này không SSH/VPS, không deploy, không bật cờ production.
