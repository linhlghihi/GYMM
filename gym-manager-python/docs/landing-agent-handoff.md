# Prompt bàn giao agent landing

Bạn đang làm dự án landing AM FITNESS tại D:\TOOL_CT_GM. Hãy nối hai form đăng ký với API quản lý hội viên đã triển khai, kiểm thử và deploy riêng landing.

Đọc trước:
- D:\TOOL_CT_GM\AGENTS.md và project-context.txt.
- D:\TOOL_VID\gym-manager-python\docs\landing-contacts-api.md — đây là hợp đồng API chính thức.

## Kiến trúc bắt buộc

Browser gửi đến endpoint cùng domain do Express landing cung cấp (đề xuất POST /api/signup). Express kiểm tra dữ liệu rồi gọi POST https://member.amfitness.vn/api/integrations/landing/contacts bằng Authorization: Bearer <token>.

Token chỉ ở backend. VPS: ssh vmadmin@160.25.81.235. Token được lưu riêng ở /home/vmadmin/GYMM/backups/contacts-release-1fbcaf5/landing-api-token.txt (chỉ vmadmin đọc). Đọc và đưa vào cấu hình runtime landing một cách bảo mật; không in token ra log, kết quả tool, chat, không commit, không nhúng vào bundle. Không đọc toàn bộ .env của hệ thống hội viên để tìm token. Dùng MEMBER_API_URL=https://member.amfitness.vn và MEMBER_CONTACT_TOKEN trong server landing.

Không kết nối trực tiếp DB, không tạo DB quản lý lead riêng, không sửa API/backend/schema của hệ thống hội viên. Không mount router leads.ts cũ vì hợp đồng khác và router đó ghi DB riêng.

## Hai form cần nối

1. Popup trial-dialog: tên, điện thoại; source=trial_popup, service=unspecified.
2. Form #signup cuối trang: tên, điện thoại, email, package, message; source=contact_form. Ánh xạ tên package sang service theo đặc tả.

Giữ nguyên giao diện, nội dung, carousel, tự mở popup mỗi lần tải, đóng bằng X/Esc, focus trên mobile và responsive hiện có. Không gộp container/repo và không tích hợp Zalo trong đợt này.

## Quy tắc gửi

- Validate cả browser và Express, giới hạn body, chống spam theo IP/khách và honeypot. Chỉ tin proxy header từ reverse proxy đã xác minh.
- Sinh UUID requestId cho một lần gửi. Retry timeout/lỗi mạng phải dùng cùng requestId và payload; khi khách thực sự sửa nội dung thì cấp UUID mới. Khóa submit khi đang gửi.
- Chỉ báo thành công sau khi API trả 200/201 và ok=true. Giữ thông tin form khi lỗi; cho retry đúng yêu cầu cũ. Xử lý rõ 401/409/413/422/429/5xx và Retry-After theo đặc tả.
- Không cho browser truyền URL đích hoặc token. Không forward cookie phiên hội viên. Không log PII/body/token và không trả lỗi nội bộ ra browser.
- Hệ thống quản lý sẽ tự gộp cùng số vào một hồ sơ, giữ từng lần gửi và thông báo. Landing không cần tự tạo hội viên hoặc phân công sale.

## Kiểm thử và deploy

- Cập nhật những test hiện còn mong đợi thông báo “Chưa thể gửi đăng ký”. Kiểm thử success, validation, timeout, retry cùng UUID, double-click, hai nguồn form, mapping dịch vụ và không lộ secret trong assets.
- Dùng Playwright theo AGENTS.md; xem ảnh và tương tác trên mobile/tablet/desktop. Không thay đổi code chưa commit của người dùng ngoài phạm vi; repo landing hiện có nhiều thay đổi và file untracked cần bảo toàn.
- Trước deploy, xác minh docker ps/inspect, port và upstream thực tế. Đích dự kiến gym-landingpage phục vụ amfitness.vn, port 4444. Giữ image/cấu hình cũ để rollback. Chỉ thay container landing.
- Tuyệt đối không restart/stop/recreate pulsefit-app-1, pulsefit-database-1, các dịch vụ Kingston hoặc thay database/volume. Không compose down toàn stack.
- Sau deploy thử một đăng ký từ mỗi form với tên rõ ràng [TEST LANDING]; kiểm tra response và, nếu có phiên nhân viên hợp lệ, tab Danh sách liên hệ cùng chuông thông báo. Không tạo tài khoản quản trị/reset mật khẩu để kiểm thử. Không tạo gói tập/thanh toán thử trên production.
- Báo cáo các file sửa, test đã chạy, image triển khai, kết quả hai form và xác nhận container ID/thời điểm khởi động của các dịch vụ ngoài phạm vi không đổi.
