# Safety, security and prototype limitations

## Controls implemented

- PBKDF2-HMAC-SHA256 salted password hashes; passwords are not stored in plaintext.
- Exact `customer`, `seller`, `admin` role checks on routes.
- Seller reads/changes products, orders, transactions, alerts only by their own `store_id`.
- Admin has no alert resolution route and no model training or retraining route.
- CSRF token for all POST web forms, per-IP/email basic login throttling, server-side validation and escaped Jinja templates.
- Login session signing key generated once locally or supplied by a 32+ character `STREAMGUARD_SECRET_KEY`; HttpOnly cookies, SameSite=Lax.
- Product removal uses soft deletion to preserve historical order information.
- Alerts do not cancel orders or automatically block users. Manual Seller processing leaves an audit history.
- Kafka consumer is idempotent and offsets commit after DB writes; published transport is tagged.
- Environment secrets, model binaries, personal SQLite data and downloaded Kaggle datasets are gitignored.

## Not production-ready without more work

- Uses a student-scale SQLite database; distributed multi-writer deployments need an external DB and additional consistency testing.
- HTTPS reverse proxy, full security assessment, backup/restore drills, distributed login rate-limiting, abuse monitoring, email verification and password reset are not provided.
- No payment processor or real order shipment integration; payment and delivery are mock/manual because the Word SRS leaves them undecided.
- No legitimate fraud verdict is claimed; the anomaly score is a raw unsupervised model decision score.
- Public dataset licenses, personal-data minimization and consent must be reviewed before publishing the project or uploading real customer data.
- Local demo model is explicitly synthetic and never represents real Kaggle performance.
- Kafka integration is code-complete but must be verified on a real Docker host; Docker installation may require manual Windows action.
- Model updates on drift are conservative and can be wrong on shifted data; continued evaluation is needed.

For a public deployment, require a security/privacy review and migration away from these prototype defaults.
