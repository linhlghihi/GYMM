# Bàn giao backend privacy AM FITNESS

## Cập nhật VPS — 27/11/2026

Đã triển khai commit `033eb59` tại `https://member.amfitness.vn`, app healthy. Chủ hệ thống yêu cầu rõ bật enforcement ngay, chấp nhận form landing cũ bị 422 trong lúc cập nhật landing. `GYM_PRIVACY_ENFORCE_CONSENT=true` và latch DB đã bật; `GYM_PRIVACY_RETENTION_APPLY=false`, chưa cài timer tự purge. Token landing hiện có được giữ nguyên. Không sửa repo/container landing; prompt phối hợp: `docs/privacy-landing-vps-prompt.md`.

- Backup cuối database, uploads, cấu hình được mã hóa Fernet trước migration; lưu tại `/home/vmadmin/GYMM/backups/privacy-release-033eb59`, bản ngoài VPS tại `D:\TOOL_VID\gym-manager-python\.local\vps-privacy-release-033eb59`. Khóa lưu riêng, không ghi trong báo cáo/Git.
- DB backup SHA256: `7db4f2b262ccf196b629ac0ef4194486c95e6386fecaaa2fcabda2eed5b9fb04`; uploads: `75a7e98e293c744dd129d1e3231195be2d2e8dffb8d37165af01878016531905`.
- Đã giải mã/kiểm tra archive ngoài VPS, restore bản backup cuối vào MariaDB tách biệt không có network ngoài, so khớp count/hash đủ 40 bảng cũ. Migration trên clone lặp hai lần không đổi dữ liệu cũ. Sau migration production, count/hash cả 40 bảng cũ tiếp tục khớp trước khi app startup.
- Image chạy: `sha256:925f1d344c1e604d6451696cc50f8ca095c902ccc510aeb8d26328870b1f2996`. Database, landing và bốn container Kingston giữ nguyên ID/start time. Clone restore đã dừng/xóa; không restore đè production.
- Smoke HTTP production đạt: không token 401; thiếu consent/sai version 422; hai nguồn form hợp lệ 201; retry cùng UUID 200/cùng receipt; đổi marketing cùng UUID 409; evidence đúng version/hash; hai thông báo; đọc hội viên và API privacy 200. Liên hệ test đã xóa mềm; phiên auth tạm đã thu hồi. Không tạo hội viên/gói tập/thanh toán thử.
- Journal enforcement đã ghi bền vững và sao chép bản mã hóa ngoài VPS. Bằng chứng nằm trong `release-verification.json`, `restore-verification.json` và `journal-initial.tar.gz` cạnh backup. Đây là bản sao tại thời điểm deploy, chưa phải cơ chế đồng bộ offsite liên tục.
- Còn cần chủ hệ thống chốt hạn/quyền lưu backup và đồng bộ journal liên tục, UI/quy trình nhân viên, staging landing và lịch retention trước khi bật tự purge. Không tự đặt ngày xóa backup hoặc xóa shared backup.

Các mục chuẩn bị/local bên dưới được giữ làm tài liệu lịch sử; trạng thái production ở mục này là trạng thái mới nhất. Không rollback về binary bỏ qua privacy sau khi latch đã bật; nếu có sự cố dùng bản privacy tương thích hoặc maintenance/hotfix, giữ DB/journal.

## Bổ sung: bản local để tích hợp landing

Theo yêu cầu tiếp theo, đã chạy preview tại `http://127.0.0.1:8100` bằng `tools/privacy/local_preview.py`; DB SQLite riêng ở `.local/privacy-preview/preview.sqlite3`, không dùng DB local cũ hoặc production. File `.local/privacy-preview/runtime.json` chứa credential/token local, được Git và Docker build context bỏ qua; không đưa nội dung vào báo cáo. Mở lại bằng `.venv\Scripts\python.exe tools/privacy/local_preview.py` từ repo. Khi cần chuẩn bị schema, dùng `--prepare` (tạo bản sao DB preview hiện có trước khi chuẩn bị).

Enforcement và retention apply đều tắt. Smoke qua HTTP thật đã đạt UI/health 200, hai nguồn form 201, retry cùng receipt 200, consent sai 422, legacy được nhận, đăng nhập và xem evidence được; dữ liệu thử đã đưa vào thùng rác. Không deploy production hoặc thay cờ landing. Prompt tích hợp local: `docs/privacy-landing-local-prompt.md`.

Ngày chuẩn bị: 27/11/2026. Phạm vi: backend trong `D:\TOOL_VID\gym-manager-python`. Đã đọc `D:\TOOL_CT_GM\docs\privacy-release-handoff.md`, hợp đồng API, ba nguồn chính sách của landing. Không có `AGENTS.md` trong repo/thư mục cha đã kiểm tra.

Ở lượt chuẩn bị ban đầu chưa deploy/SSH; các test dùng dữ liệu giả trong DB local riêng. Lượt deploy VPS tiếp theo đã được chủ hệ thống yêu cầu và ghi ở mục cập nhật trên. `PRIVACY_RELEASE_ENABLED` của landing không bị thay đổi bởi agent backend; không có chức năng gửi Zalo.

## API và bằng chứng consent

`POST /api/integrations/landing/contacts` giữ Bearer token, hạn body, rate limit và response receipt hiện có. Trường mới:

```json
{"consent":{"noticeVersion":"2026-11-27.1","consultation":true,"adultOrGuardian":true,"marketingZalo":false}}
```

- Chính xác bốn trường; không ép kiểu `1`/`"true"` thành boolean. Consent sai hoặc version không hiện hành trả 422. Manual intake không được giả lập checkbox landing.
- Thiếu consent trong chuyển tiếp vẫn nhận và ghi `legacy_unverified`. Không backfill consent cho bản ghi cũ. Lần gửi có consent mới có hàng bằng chứng riêng.
- Canonical payload hash gồm consent; cùng UUID/nội dung trả cùng receipt. Cùng UUID đổi lựa chọn trả 409. Replay không gia hạn retention. Receipt đã purge trả 410, không tái tạo dữ liệu.
- Timestamp do server đặt. `server/privacy_policies/2026-11-27.1.json` chứa nguyên bản UTF-8 chuẩn hóa newline của `consent.ejs`, `privacy.ejs`, `privacy.ts`, kèm HTML đã thay biến version/pháp nhân. SHA256 trên canonical JSON được lưu ở policy và mỗi bằng chứng. Không chỉ lưu checkbox. DB policy bất biến: nội dung đổi cùng version sẽ bị từ chối.
- `marketingZalo=true` là `pending_verification`; không có route nâng thành quyền gửi. Không coi số điện thoại đã được xác minh chỉ vì khách điền form. Mọi metadata nội bộ đều có `marketingSendAllowed=false`.
- GET contact detail thêm `privacy`, mỗi submission thêm `consentEvidence`; list thêm `privacy`. Bản gửi hết hạn không lộ trong danh sách/chi tiết vận hành. Phần frontend hiện tại chưa trình bày đầy đủ metadata này.
- Việc gửi form mới không xóa suppression. Rút tư vấn dừng follow-up, bỏ thông báo tư vấn và chặn đổi trạng thái/chuyển hội viên để tiếp tục xử lý. Rút marketing giữ suppression riêng. Không có API tự cấp lại đồng ý.

## Schema và migration

Thêm 10 bảng, không sửa layout hoặc xóa bảng hội viên/chứng từ/liên hệ cũ:

| Bảng | Vai trò |
|---|---|
| privacy_control | Khóa giao dịch chung, latch enforcement, fingerprint khóa HMAC |
| privacy_policies | Bản chính sách không chứa dữ liệu khách và hash theo version |
| contact_privacy | Căn cứ ghi nhận, deadline, cờ rút đồng ý, trạng thái purge |
| contact_consents | Lựa chọn và bằng chứng từng submission, hạn 90 ngày |
| privacy_identities | HMAC số đã gắn với liên hệ, không lưu số thô ở bảng này |
| privacy_suppressions | Chặn tư vấn/marketing theo HMAC, không bị form mới reset |
| privacy_requests | Yêu cầu quyền dữ liệu, phân công, xác minh, deadline, trạng thái/version |
| privacy_holds | Căn cứ giữ riêng, mã hồ sơ nội bộ, người đặt, ngày hết hạn |
| privacy_audits | Actor, hành động, thời gian, ID yêu cầu; không log nội dung khách |
| privacy_erasures | Nhật ký tối thiểu để phát lại erasure/suppression khi restore |

Lệnh chuẩn bị cho đợt deploy sau (chưa thực hiện production):

```sh
python -m server.migrate_privacy
```

Migration kiểm tra schema trước khi thêm bảng, chạy lại được, không import `main`/startup và không suy diễn consent. MariaDB DDL có auto-commit: nếu bị ngắt thì giữ bảng đã tạo và chạy lại, không dùng DROP để làm lại. Giữ nguyên policy/bằng chứng đã ghi. Không chạy seed hoặc reset database.

Khóa giao dịch `privacy_control` được lấy trước mọi intake/update/conversion/workflow/retention liên quan. Các quyết định mutation dùng current read (`FOR UPDATE` + refresh ORM), kể cả khi bước xác thực đã mở snapshot REPEATABLE READ cũ. Test MariaDB kiểm tra cạnh tranh withdraw/resubmit/retry và snapshot nhân viên có trước withdrawal/hold. Cách này ưu tiên tính nhất quán; khi dữ liệu liên hệ lớn cần đo thời gian job vì job giữ khóa trong giao dịch purge.

## Workflow quyền dữ liệu

Các route dưới dùng session nhân viên + Origin/CSRF hiện có; Bearer token landing không dùng được. Coach bị chặn. Không có endpoint công khai chỉ cần biết số điện thoại là được đọc/xóa dữ liệu.

| Route | Quyền/chức năng |
|---|---|
| POST /api/privacy/contacts/{id}/requests | Admin/manager/receptionist tiếp nhận qua email/phone |
| GET /api/privacy/requests | Quản lý xem tất cả; receptionist chỉ thấy việc được giao; lọc status/overdue, phân trang |
| PATCH /api/privacy/requests/{id} | Acknowledge, verify; quản lý được assign/reject/điều chỉnh deadline |
| POST /api/privacy/requests/{id}/fulfill | Chỉ người được giao hoặc quản lý; phải xác minh trước |
| GET /api/privacy/policies/{version} | Nhân viên đọc snapshot/hash chính sách |
| POST /api/privacy/contacts/{id}/holds | Chỉ admin/manager tạo căn cứ giữ |
| POST /api/privacy/holds/{id}/release | Chỉ admin/manager gỡ căn cứ giữ |
| GET /api/privacy/contacts/{id}/audit | Chỉ admin/manager đọc audit và căn cứ giữ |

Tạo yêu cầu: `{requestId: UUID, kind: access|export|correct|erase|withdraw, purpose: all|consultation|marketing, channel: email|phone}`. `purpose` ngoài `withdraw` phải là `all`. UUID chống tiếp nhận trùng. Deadline mặc định: phản hồi sau 2 ngày làm việc (bỏ thứ bảy/chủ nhật theo giờ Việt Nam), xử lý sau 15 ngày; đây là mục tiêu vận hành, chưa có lịch nghỉ lễ. Quản lý có thể điều chỉnh `dueAt` có múi giờ với `reasonCode=applicable_deadline|holiday_adjustment` và audit.

PATCH yêu cầu luôn gửi version hiện tại. Verify: `action=verify`, `method=callback_registered_phone|reply_registered_email|in_person`, `identityConfirmed=true`. Đây là xác minh thủ công do nhân viên chịu trách nhiệm, **không phải OTP tự động**. Không lưu ảnh CCCD hoặc bản ghi âm. Ghi nhận người xác minh/phương thức/thời điểm. Assign cần `assignedTo`; reject cần `reasonCode=identity_not_verified|out_of_scope|duplicate_request`.

Fulfill gửi `{version}`; yêu cầu sửa thêm `changes` chỉ gồm name/phone/email. Sửa không viết lại bằng chứng cũ hoặc gia hạn retention. Yêu cầu access/export và erase chỉ admin/manager thực hiện, kể cả khi receptionist là người tiếp nhận. Access/export tạo JSON trong RAM, `Cache-Control: no-store, private`, không tạo file export/URL tĩnh. Một yêu cầu đã hoàn thành không được thực hiện lần nữa; nhận 409 thì tải lại trạng thái, không tự ghi đè.

Hold cần `reasonCode=legal_obligation|dispute|verified_request`, mã hồ sơ nội bộ `reference`, `expiresAt` có múi giờ. Hold áp dụng tập dữ liệu của một liên hệ; không được dùng làm quyền marketing. Dữ liệu đã hết hạn nằm trong hold không xuất hiện ở route vận hành; quản lý chỉ lấy bản sao qua yêu cầu đã xác minh. Erase có hold trả `blocked_hold`; sau khi gỡ hold, quản lý tiếp tục cùng yêu cầu/version mới.

Phạm vi erase là dữ liệu thu qua contact intake. Hội viên và chứng từ có nghiệp vụ/căn cứ khác không bị xóa tự động; yêu cầu liên quan những dữ liệu đó phải xử lý theo quy trình tương ứng, không coi hoàn thành contact erase là đã xóa toàn bộ dữ liệu trong hệ thống.

## Retention và xóa PII

- Hồ sơ liên hệ: 90 ngày từ form chủ động hợp lệ gần nhất. Trong chuyển tiếp, form cũ được API chấp nhận vẫn là một yêu cầu chủ động mới để tính thời hạn, **không** biến thành bằng chứng consent. Dữ liệu cũ dùng timestamp bản gửi từ landing gần nhất; nếu không có thì lấy thời điểm tạo. Không dùng ngày chạy migration làm mốc mới.
- Replay UUID, ghi chú, sửa hồ sơ, phân công hoặc form manual lặp lại không kéo dài hạn. Hồ sơ manual mới bắt đầu 90 ngày từ lúc tạo. Form sau rút tư vấn không gia hạn hồ sơ bị rút.
- Mỗi submission/bằng chứng/lựa chọn marketing có hạn 90 ngày riêng; form mới không giữ vô hạn các lần gửi cũ. Ghi chú/activity có hạn 90 ngày riêng. Policy không PII được giữ để đối chiếu.
- Purge làm sạch tên/số/email, liên kết customer/sale/conversion và lịch hẹn trong lead; payload/hash/service submission; xóa hàng consent; làm sạch details activity/ghi chú/request, reference hold; xóa marker đọc thông báo liên quan. Không chỉ xóa mềm. Giữ skeleton ID/UUID để ngăn retry tái tạo dữ liệu đã xóa.
- Không sửa/xóa Person, Customer, membership, payment, chứng từ hoặc dữ liệu sinh trắc học. Không quét/xóa backup dùng chung. Dữ liệu đã tải ra máy nhân viên cần chính sách lưu/xóa ở thiết bị; backend không thể thu hồi bản sao ngoài hệ thống.
- HMAC suppression và nhật ký tối thiểu là dữ liệu giả danh có kiểm soát, không được quảng cáo là hoàn toàn vô danh. Chưa tự xóa chúng: phải giữ đủ để tránh hồi sinh từ backup và chống tự cấp lại đồng ý. Chủ hệ thống cần duyệt thời hạn/truy cập, lưu giữ/luân chuyển khóa.

Dry-run mặc định:

```sh
python -m server.privacy_cli retention
# Chỉ sau khi duyệt đúng kết quả dry-run:
python -m server.privacy_cli retention --apply-reviewed-digest <digest-vua-duyet>
```

Nếu tập cần purge hoặc hold thay đổi thì lệnh apply từ chối, cần dry-run lại. `python -m server.privacy_daily` luôn dry-run trước, chỉ apply khi `GYM_PRIVACY_RETENTION_APPLY=true`. Có mẫu systemd service/timer tại `tools/privacy/`, chạy mỗi ngày 03:30 giờ Việt Nam. **Chưa cài/bật timer**; khi triển khai phải giám sát kết quả, lỗi và đồng bộ journal ra nơi lưu độc lập.

## Backup, restore và rollback

Thêm `cryptography==50.0.2`; dùng [Fernet có xác thực](https://cryptography.io/en/latest/fernet/). Helper xử lý artifact tối đa 128 MiB plaintext để giới hạn RAM. Với dump lớn hơn phải dùng công cụ backup streaming mã hóa đã được duyệt; không cắt dump hoặc dùng helper vượt hạn.

```sh
python -m server.privacy_cli encrypt-backup <consistent-dump> <new-encrypted-file> --owner-policy-confirmed
python -m server.privacy_cli journal-digest
```

Chủ hệ thống phải xác nhận quyền truy cập và `GYM_PRIVACY_BACKUP_RETENTION_DAYS` trước encrypt. Khóa ngoài Git/log/backup. Helper không xóa file nguồn và không tự xóa shared backup; người vận hành quản lý file tạm plaintext trong khu vực riêng và dọn theo chính sách đã duyệt. Backup SQL vẫn cần tính nhất quán (`single-transaction` cho InnoDB hoặc dừng ghi) và backup uploads/config tương ứng.

Trước mỗi commit rút đồng ý/purge/enforce, backend ghi encrypted journal intent ra filesystem bằng exclusive create, fsync, quyền file 0600/thư mục 0700 trên POSIX. Journal nằm riêng với DB snapshot. Nếu ghi journal lỗi thì transaction không được commit. Nếu crash giữa journal và DB commit, restore áp intent theo hướng bảo vệ dữ liệu; có thể xóa/chặn cả thao tác chưa xác nhận commit. File hỏng hoặc thiếu khóa làm replay dừng, không mở hệ thống để bỏ qua.

Journal purge giữ ID/UUID receipt tối thiểu, không giữ payload khách. Nếu backup có trước cả bản đăng ký đã xóa, replay tạo skeleton vô danh để UUID cũ vẫn trả 410 và ID liên hệ cũ không bị cấp lại cho người mới. Kiểm tra thời điểm tạo/request key giúp phát hiện ID thuộc nhánh phục hồi khác; trường hợp xung đột phải giữ offline để đối soát. Bảng journal dùng LONGTEXT trên MariaDB để không cắt danh sách receipt của liên hệ có nhiều lần gửi.

Quy trình restore bắt buộc:

1. Giữ app/ingress offline; đặt `GYM_PRIVACY_MAINTENANCE=true` để app từ chối startup. Khôi phục vào DB tách biệt trước, không đè production đang ghi.
2. Lấy backup mã hóa + **journal mới nhất từ kho độc lập**, hai khóa đúng, và digest journal đã đối chiếu với mốc được ghi nhận ngoài DB. Không dùng journal cũ nằm trong cùng bản backup để tự xác nhận nó là mới nhất.
3. Giải mã trong workspace riêng: `python -m server.privacy_cli decrypt-backup <encrypted> <new-plaintext> --offline`; restore bằng công cụ DB, chạy migration privacy nếu backup chưa có bảng.
4. `python -m server.privacy_cli replay --offline --expected-journal-digest <digest-da-xac-minh>`. Replay idempotent, áp cả purge, suppression và enforcement; đối chiếu fingerprint HMAC để không vô tình đổi khóa. Quyết định xóa mới nhất thắng hold cũ từ backup.
5. Chạy retention dry-run/apply được duyệt, kiểm tra dữ liệu bị xóa không sống lại và yêu cầu rút không bị mở lại; xác nhận bản restore kín hoàn chỉnh rồi mới bỏ maintenance/mở ingress. Nếu journal bị mất hoặc không biết có phải mới nhất, không thể cam kết phục hồi an toàn; giữ offline để đối soát.

Rollback trước phát hành privacy chỉ được đổi app trong khi giữ DB/journal. Sau khi có consent/rút đồng ý hoặc latch enforcement, **không rollback về binary bỏ qua privacy**. Nếu cần rollback mã mới, dùng bản vẫn hiểu schema/consent/suppression/journal, hoặc maintenance và hotfix. Không DROP các bảng privacy, không reset khóa, không tắt enforcement để làm form cũ đi qua. Không restore đè để rollback ứng dụng vì sẽ mất dữ liệu mới.

## Cấu hình và thứ tự phối hợp phát hành

| Biến | Mục đích/mặc định |
|---|---|
| GYM_PRIVACY_ENFORCE_CONSENT | `false` khi chuyển tiếp; sau bật có latch, giảm cờ không xóa latch |
| GYM_PRIVACY_HMAC_KEY | Secret ngẫu nhiên tối thiểu 32 ký tự, dùng ổn định; đổi/mất khóa sẽ bị chặn |
| GYM_PRIVACY_BACKUP_KEY | Khóa Fernet, lưu độc lập và hạn chế truy cập |
| GYM_PRIVACY_JOURNAL_DIR | Đường dẫn tuyệt đối bền vững; compose dùng `/app/privacy-journal/events` trong volume riêng |
| GYM_PRIVACY_BACKUP_RETENTION_DAYS | Chủ hệ thống phải xác nhận; để trống mặc định |
| GYM_PRIVACY_RETENTION_APPLY | `false` mặc định; chỉ bật sau duyệt dry-run/hold/backup |
| GYM_PRIVACY_MAINTENANCE | `true` khi restore để startup bị chặn |

Compose/Dockerfile đã chuẩn bị volume journal và quyền user ứng dụng, chưa apply production. Volume riêng trên cùng VPS chưa phải backup độc lập; cần sao chép journal có kiểm soát ra kho khác trước phát hành.

1. Doanh nghiệp xác nhận nội dung chính sách, người xử lý/đầu mối, nhà cung cấp/vị trí VPS và backup, căn cứ/thời hạn giữ, quyền truy cập và các nghĩa vụ tổ chức trong tài liệu landing. Nếu đổi nội dung, tăng version và snapshot ở cả hai repo.
2. Đợt deploy được ủy quyền riêng: backup đầy đủ đã mã hóa/kiểm tra restore; migration additive; deploy backend với enforcement **false**. Thiết lập journal bền vững/độc lập, khóa, giám sát và workflow nhân viên; không restart DB/Kingston.
3. Trên staging chạy cả hai form landing mới với upstream thật: lựa chọn marketing cả true/false, UUID retry, thiếu/sai consent, withdraw/resubmit, export/erase/hold, retention và restore.
4. Xác nhận nội dung đúng vận hành; landing agent deploy `PRIVACY_RELEASE_ENABLED=true`. Sau khi kiểm tra đủ hai form, chạy `python -m server.privacy_cli enforce --landing-release-confirmed` và cấu hình enforcement true cho lần khởi động sau. Không bật bước này khi landing production còn hợp đồng cũ.
5. Tab landing cũ nhận 422 phải tải lại; không downgrade/bỏ consent. Duyệt dry-run và danh sách hold rồi bật job apply/timer, kiểm tra journal copy độc lập. Theo dõi lỗi và deadline yêu cầu.

## Kiểm thử và phần còn thiếu

Bộ `tests/test_privacy.py` có dữ liệu giả, kiểm tra consent/legacy, validation, idempotency, actor/role/CSRF, xác minh, withdraw theo mục đích, suppression số cũ sau sửa, retention riêng/hold, purge PII/giữ member, migration bảo toàn bảng cũ, backup mã hóa/tamper và replay. MariaDB dùng database tên ngẫu nhiên riêng, kiểm tra cạnh tranh thực và dump → mã hóa → giải mã → restore → replay. Không dùng dữ liệu khách thật.

Kết quả local đã ghi nhận:

| Nhóm kiểm tra | Kết quả |
|---|---|
| Privacy + contacts + insights/alerts + day passes + audit/payment notes (SQLite) | 52 passed, 3 skipped dành riêng MariaDB |
| Security/observability, chạy process riêng | 12 passed |
| Privacy trên MariaDB 10.11, vòng đầy đủ trước các test biên bổ sung | 27 passed, 1 skipped dành riêng SQLite |
| MariaDB sau sửa current-read: cạnh tranh, snapshot xác thực cũ, dump/restore, retention, erase, transition, latch | 7 passed |
| Vòng cuối MariaDB sau bổ sung tombstone: 3 test mysql, migration, retention, erase | 6 passed, 26 deselected |
| Vòng cuối SQLite: restore, journal, erase, retention, gồm backup có trước bản đăng ký | 6 passed, 1 skipped dành MariaDB, 25 deselected |
| Build Docker và compile Python | Thành công; image local `pulsefit-app:privacy-local-20261127` |
| Runtime container local, network none, user không phải root | Consent, withdrawal, erase, replay đạt; journal 0700/file 0600 |
| Snapshot chính sách | Khớp cả 3 file nguồn landing đã đọc |

Image local cuối: `sha256:f9e0f4f68e5c4686d055378ef84cc7519e6cdb0e298820cb02f9f91608792620` (không push/deploy). Các lần chạy này có test trùng giữa engine/vòng sửa, không cộng các số thành số test riêng biệt. Những skip theo engine đã có bài tương ứng chạy ở engine thích hợp.

Lưu ý test harness: khi chạy chung với suite security cũ, global cấu hình DB tạm của các module gây lỗi setup (kết nối/path DB); đã tách suite security sang process riêng và cả 12 test đều đạt. Các cảnh báo deprecation của TestClient/Query.get hiện có không phải lỗi test. Không sửa DB hay môi trường production để chạy test.

Các việc ngoài lượt backend này còn phải hoàn thành trước release:

- Nối màn hình quản lý privacy/hiển thị bằng chứng với các API mới; hiện workflow có API, chưa có màn hình riêng. Nhân viên chưa được coi là đã có quy trình vận hành chỉ vì API tồn tại.
- Chủ hệ thống phân công người xử lý, xác nhận danh tính thủ công và bàn giao bản sao an toàn; kiểm tra ngày nghỉ lễ/thời hạn thực tế.
- Xác nhận cấu hình lưu/đồng bộ journal, ACL và hạn backup/exports bên ngoài, quản lý/luân chuyển khóa; áp dụng bảo vệ cho backup cũ trong đợt vận hành riêng. Không có cơ chế tự biết journal ngoài DB là bản mới nhất: cần mốc đối soát độc lập.
- Cài timer, bật apply sau duyệt, cảnh báo job lỗi và diễn tập restore trên hạ tầng staging thực. Helper không thay hệ thống backup production đầy đủ.
- Xác minh chủ số và điều kiện Zalo chưa triển khai; không gửi tin. Re-consent sau withdrawal chưa có workflow riêng, nên luôn tiếp tục chặn.
- Các xác nhận pháp nhân, nhà cung cấp, đánh giá tác động/chuyển dữ liệu, thỏa thuận xử lý, sự cố, ảnh/lời chứng thực và nghĩa vụ website nằm ở doanh nghiệp/đơn vị phụ trách; báo cáo kỹ thuật này không xác nhận đã hoàn tất các nghĩa vụ đó.
