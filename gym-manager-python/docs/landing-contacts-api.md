# Landing → Danh sách liên hệ

Chỉ gọi API từ backend landing, không từ trình duyệt. Repo này không sửa landing.

## Privacy — đã deploy VPS ngày 27/11/2026

Production `member.amfitness.vn` đã bật enforcement theo yêu cầu chủ hệ thống: payload thiếu consent trả 422. Mô tả chế độ chuyển tiếp bên dưới chỉ áp dụng nơi chưa bật latch (ví dụ preview local).

Thêm trường `consent` vào payload hiện có:

```json
{"noticeVersion":"2026-11-27.1","consultation":true,"adultOrGuardian":true,"marketingZalo":false}
```

Chỉ nhận đúng bốn trường, boolean thật, version hiện hành; hai trường bắt buộc phải là `true`. Nếu có `consent` nhưng sai thì trả 422 ngay cả trong chuyển tiếp. Mặc định `GYM_PRIVACY_ENFORCE_CONSENT=false`: thiếu consent vẫn nhận, đánh dấu `legacy_unverified`; không cấp quyền quảng cáo. Không tự loại bỏ consent khi retry lỗi.

UUID + payload đã chuẩn hóa, bao gồm consent, là khóa idempotency. Thay lựa chọn với cùng UUID trả 409; replay nội dung giống nhau không gia hạn lưu trữ. UUID đã bị purge trả 410, không được tự phát lại thông tin cũ bằng UUID mới.

`marketingZalo=true` chỉ ghi nhận `pending_verification`; backend luôn trả `marketingSendAllowed=false` trong dữ liệu nội bộ. Form cùng số không gỡ trạng thái đã rút đồng ý. Landing chỉ nhận receipt, không nhận trạng thái privacy hoặc dữ liệu nội bộ của khách.

Chỉ bật enforcement sau khi landing phát hành đúng phiên bản/cờ mới. Cờ bắt buộc có latch trong DB và journal để rollback cấu hình không âm thầm tắt kiểm tra. Xem `privacy-backend-handoff.md` để biết workflow, migration và thứ tự triển khai.

## Kết nối

POST https://member.amfitness.vn/api/integrations/landing/contacts

Headers: Content-Type: application/json; Authorization: Bearer <token>.
Token riêng GYM_LANDING_API_TOKEN tối thiểu 32 ký tự ngẫu nhiên. Không dùng token DAH, không đưa token vào JS/HTML/Git/log. Không cần cookie/CSRF/CORS. Chưa cấu hình token: 503.

```json
{"requestId":"7f1b50d1-ad99-4371-a233-dab7f116ec91","source":"contact_form","name":"Khách thử","phone":"0901234567","email":"","service":"gym","message":"Tư vấn lịch tập"}
```

Tên bắt buộc 1–100 ký tự; phone: 0 + 9 số hoặc +84 + 9 số, bỏ dấu cách/chấm/gạch ngang. Email tùy chọn tối đa 254, message tối đa 1000. JSON tối đa 16KB; không gửi trường ngoài hợp đồng.

| Form | source | Ánh xạ |
|---|---|---|
| Popup tập thử | trial_popup | trial-name → name, trial-phone → phone, service=unspecified |
| Form cuối trang | contact_form | name/phone/email/message; package theo bảng dưới |

| package | service |
|---|---|
| Gym | gym |
| PT | pt |
| Yoga | yoga |
| Steptok | steptok |
| Dancekid | dancekid |
| Chưa xác định/trống | unspecified |

Dịch vụ quan tâm không phải ID gói bán. Không gửi số tiền, trạng thái, sale hay customerId.

## Response và retry

- 201: `{"ok":true,"receiptId":123,"duplicate":false}`: đã commit lần gửi mới, có thể gộp vào hồ sơ cùng số.
- 200: cùng requestId/nội dung đã lưu; duplicate=true.
- 409: cùng requestId nhưng khác nội dung.
- 401 token sai; 422 dữ liệu sai; 413 quá lớn; 429 quá giới hạn với Retry-After; 503 chưa cấu hình/tạm không khả dụng.

UUID được tạo một lần cho mỗi lần gửi chủ động. Retry lỗi mạng/timeout/5xx phải giữ nguyên UUID và payload; thử lại sau 1,3,10 giây rồi cho khách thử lại cùng yêu cầu. Khi khách sửa nội dung, cấp UUID mới. Với 429 chờ Retry-After; không tự retry 401/409/422. Chỉ báo thành công khi nhận 200/201 với ok=true; giữ dữ liệu form khi lỗi. Không trả lỗi nội bộ hoặc token cho browser.

```js
// Node backend landing
const response = await fetch(new URL('/api/integrations/landing/contacts', process.env.MEMBER_API_URL), {
  method: 'POST',
  headers: {'Content-Type':'application/json', Authorization:'Bearer '+process.env.MEMBER_CONTACT_TOKEN},
  body: JSON.stringify(validatedSubmission),
  signal: AbortSignal.timeout(10000)
});
const result = await response.json();
```

```sh
curl --fail-with-body "$MEMBER_API_URL/api/integrations/landing/contacts" \
  -H "Authorization: Bearer $MEMBER_CONTACT_TOKEN" \
  -H "Content-Type: application/json" --data-binary @submission.json
```

Backend landing cần giới hạn theo khách/IP, honeypot, validate đầu vào và endpoint cùng domain cho browser; không cho khách chọn URL đích hoặc token. API quản lý giới hạn riêng 60 request/phút/IP. Nghiệm thu sau khi nối cả hai form: lưu → danh sách → thông báo, retry không trùng, lỗi mạng không báo thành công giả.

## API nội bộ

Các endpoint này dùng phiên nhân viên + CSRF, không dùng token landing:

- GET/POST /api/contacts; GET/PATCH/DELETE /api/contacts/{id}.
- POST /api/contacts/{id}/restore, /notes, /link-member.
- GET /api/contacts/summary; GET /api/contacts/member-candidates?phone=...
- List hỗ trợ q,status,source,serviceCode,salesEmployeeId,trash,overdue,dateFrom,dateTo,page,pageSize.
- PATCH/DELETE/notes/restore/link cần version hiện tại. 409: tải lại, không tự ghi đè. followUpAt phải là ISO8601 có múi giờ.
- DELETE là xóa mềm. Admin/manager xóa/khôi phục; admin/manager/receptionist xử lý còn lại; coach bị chặn.
- Tạo thủ công cần requestId; server đặt source=manual.
- Chuyển đổi dùng POST /api/members với sourceContactId, sourceSubmissionId, contactVersion, contactConversionKey(UUID). Đổi số cần confirmedPhone bằng số chuẩn hóa cuối. Tạo riêng khi trùng số cần confirmedDuplicatePhone và duplicatePhoneReason. Retry cùng key/payload trả hồ sơ đã tạo, không thu tiền lần nữa.
- Email hồ sơ hội viên giới hạn 120 ký tự; không tự cắt email dài từ bản đăng ký gốc.
