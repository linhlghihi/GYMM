# Contacts rollout runbook

## Safety gates

Production: vmadmin@160.25.81.235, /home/vmadmin/GYMM/gym-manager-python.
Only replace pulsefit-app-1. Database is pulsefit-database-1, volume pulsefit_database_data.
Landing gym-landingpage and all other containers are out of scope.

Never run compose down, volume removal, database restore over production, DROP/TRUNCATE, or database reseeding. Roll back the application image only; retain the new tables and all new registrations. MariaDB currently has binary logging disabled: restoring an earlier dump would lose subsequent writes.

Deploy only in a confirmed maintenance window (default after 22:00 Asia/Ho_Chi_Minh), after in-flight requests finish and staff/device writers are quiescent. Do not stop the application during active check-in or payments. Build first, before maintenance. If writers cannot be quiesced, defer cutover.

## Backup and restore evidence

1. Record container IDs, image IDs, start times, upstreams, free space and database identity. Keep old application image tagged with timestamp; preserve protected runtime env/config outside Git.
2. Use the database container's mariadb-dump, credentials supplied inside container (never printed): --single-transaction --quick --routines --triggers --events --hex-blob, all application tables. Verify return codes; compression must not mask dump failures. File permissions 0600, directory 0700.
3. Backup uploads as well. Do not copy raw live MariaDB volume files.
4. Copy backups off VPS to local D drive. SHA-256 must match. No database dumps or secrets in Git/build context.
5. Restore to an isolated MariaDB of the same version, on loopback only and separate storage. No app jobs, webhooks or real integrations against the clone. Compare table row counts and deterministic row hashes. Execute python -m server.migrate_contacts twice; all old table fingerprints must remain unchanged.
6. Take a fresh final backup after writers stop and before production migration. Earlier rehearsal backup does not replace final backup.

## Migration and cutover

Build and retain a versioned candidate image. Configure GYM_LANDING_API_TOKEN using a randomly generated secret of at least 32 characters, in protected server env only. The landing team receives it out of band; docs contain placeholders only.

Run python -m server.migrate_contacts using the candidate image and the existing application's database connection, explicitly overriding the command: do NOT start a second application against production. This command imports models/database only, not main. It adds contact_leads, contact_submissions, contact_activities and checks existing target schemas; no backfill or alteration of old tables.

Compare protected old table counts/hashes before and after this command while writers remain stopped. On discrepancy, stop rollout and investigate; do not auto-restore or attempt schema repair.

Start only the app service from the candidate image; do not recreate database or landing. Health-check liveness/readiness, login and protected access. Existing startup housekeeping is unchanged by this feature; verify pending migrations before deployment.

Smoke tests: list contacts, CRUD a clearly named test lead, ingest both source values, retry same UUID, verify notifications and restricted coach access. Put the test lead into trash through the application; do not delete raw SQL rows. Do not create test financial transactions on production. Verify existing member detail, package/payment views and DAH connection.

If failure: restore the saved application image and prior app config, keeping the database including new tables. Never drop new tables as rollback. Record the time, image, commands, verification results and backup manifests. Verify the IDs/start times of database and landing remain unchanged.

## Verification already performed locally (27 Nov 2026)

- Full dump + uploads backup: VPS backups/contacts-20261127T043233Z, off-VPS D:/TOOL_VID/.tmp/contacts-backup-20261127.
- Dump 84,751,495 bytes uncompressed; compressed SHA-256: 15aecc46b408743517cd1e2ce4b6213fd87edf98873c941e414de270d9681173.
- Restore on MariaDB 10.11.18; migration repeated twice; all 37 existing table row counts and SHA-256 hashes unchanged. Detailed private evidence is restore-verification.json beside the backup.
- Concurrent ingestion: 12 distinct requests for one phone → one contact/12 submissions; 12 retries of one UUID → one submission.
- Do not interpret these checks as production deployment. The maintenance-window cutover is a separate final gate.

The landing repo is not modified by this change. Its owner must implement the two form submissions using landing-contacts-api.md and then validate live end-to-end flows.
# Kết quả triển khai 27/11/2026

- Bản ứng dụng: `1fbcaf5`, đã chạy healthy trên `https://member.amfitness.vn`.
- Backup cuối trước migration: `/home/vmadmin/GYMM/backups/contacts-release-1fbcaf5`; bản sao ngoài VPS: `D:\TOOL_VID\.tmp\contacts-release-1fbcaf5`.
- `database-final.sql.gz`: SHA256 `5c816be9d924f30aa8ac5c08ee70462e7d79a9176e36ec4296518f85b07c0c2b`.
- `uploads-final.tar.gz`: SHA256 `8b73fac525b293e7e927905ae09975a0110aaa5f43a45d18e21692c473335158`.
- Dừng riêng app khi lấy backup cuối; đối chiếu số dòng và hash toàn bộ dữ liệu 37 bảng cũ trước/sau migration đều khớp. Thêm ba bảng liên hệ.
- Bổ sung `https://member.amfitness.vn` vào `GYM_ALLOWED_ORIGINS`, giữ các origin cũ.
- Smoke production: hai nguồn form trả 201, retry trả 200 và cùng receipt; cùng số tạo một liên hệ/hai submissions/hai thông báo; đọc hội viên thành công. Hồ sơ `[TEST DEPLOY 1fbcaf5]` đã xóa mềm. Phiên kiểm thử tạm đã thu hồi.
- Database, landing và bốn container Kingston giữ nguyên ID và thời điểm khởi động. Bằng chứng: `release-verification.json` trong thư mục backup.
- Image cũ giữ ở `pulsefit-app:before-contacts-1fbcaf5`. Khi rollback ứng dụng, giữ DB hiện tại; không restore đè dữ liệu phát sinh.
- Landing chưa nối form; bàn giao theo `landing-agent-handoff.md` và `landing-contacts-api.md`.

