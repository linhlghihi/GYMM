# Prompt agent landing — phối hợp bản VPS có enforcement

Làm việc tại `D:\TOOL_CT_GM`. Hãy cập nhật hai form AM FITNESS và triển khai riêng landing để tương thích với backend privacy trên VPS. Chủ hệ thống đã yêu cầu bật enforcement backend; form thiếu/sai consent sẽ bị trả 422.

Đọc `AGENTS.md`/`project-context.txt` của repo landing, `docs/privacy-release-handoff.md` và hai tài liệu backend:
- `D:\TOOL_VID\gym-manager-python\docs\landing-contacts-api.md`
- `D:\TOOL_VID\gym-manager-python\docs\privacy-backend-handoff.md`

API production: `POST https://member.amfitness.vn/api/integrations/landing/contacts`. Browser gọi Express cùng origin; Express gọi backend bằng token landing đã cấu hình. Giữ nguyên token đang hoạt động; không in token, .env, header Authorization hoặc dữ liệu khách ra tool/chat/log, không commit hay đưa vào bundle. Không dùng token local ở `.local/privacy-preview` cho production.

Payload giữ trường cũ và phải thêm đúng:
```json
{"consent":{"noticeVersion":"2026-11-27.1","consultation":true,"adultOrGuardian":true,"marketingZalo":false}}
```
Boolean thật, đúng bốn trường. Checkbox consultation/adultOrGuardian bắt buộc và không tự tick; marketing tùy chọn, mặc định false. Không tự bỏ consent hoặc giả lập true khi API báo lỗi. Nội dung policy/version phải khớp snapshot backend; nếu cần đổi, phối hợp tăng version trước khi deploy.

Nối cả popup `trial_popup` và form cuối trang `contact_form`; mapping dịch vụ theo spec. Giữ UUID và payload khi retry; đổi lựa chọn/nội dung thì tạo UUID mới. Chỉ báo thành công sau 200/201 và ok=true. Xử lý 409/410/422/429/5xx đúng hợp đồng. Tab cũ gặp 422 phải hướng dẫn tải lại; không fallback hợp đồng cũ. Zalo mới ghi nhận lựa chọn, chưa gửi tin hoặc xác minh chủ số.

Kiểm thử local/staging bằng dữ liệu giả trước: hai form, marketing true/false, thiếu checkbox/sai kiểu/sai version, retry/double-click, UUID đổi consent, responsive và chính sách. Giữ các thay đổi chưa commit hiện có. Không sửa repo backend hoặc truy cập trực tiếp database.

Sau test, kiểm tra cấu hình và image container `gym-landingpage`, backup image/cấu hình cũ một cách bảo mật, rồi deploy **chỉ landing**, bật `PRIVACY_RELEASE_ENABLED=true` trong runtime production. Xác minh port/upstream thực tế trước khi thay container. Không restart pulsefit-app-1, database, Kingston; không compose down toàn stack và không tắt enforcement backend.

Nghiệm thu live bằng hai đăng ký rõ tên `[TEST LANDING PRIVACY]`, xác nhận receipt/evidence theo API và thông báo liên hệ. Không tạo hội viên, gói tập hoặc thanh toán thử. Danh sách/chuông hiện polling khoảng 30 giây. Nếu không có phiên nhân viên hợp lệ thì báo phần UI chưa xác minh; không reset mật khẩu/tạo admin production để test.

Báo lại commit/image, kết quả hai form, cờ runtime, kiểm tra policyVersion và phần còn thiếu. Không đưa secret hoặc thông tin khách thật vào báo cáo. Nếu lỗi sau phát hành, giữ consent/enforcement; không rollback sang form cũ bỏ consent. Không coi việc bật cờ là đã hoàn tất các xác nhận pháp lý/vận hành còn ghi trong handoff.
