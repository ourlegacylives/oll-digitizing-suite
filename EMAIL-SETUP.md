# Sprocket transactional email
Verify your sending domain in Resend, then set Cloudflare Worker secrets RESEND_API_KEY and EMAIL_FROM (e.g. Sprocket <hello@sprocket.media>, only after verifying the domain). Deploy. Existing signup secret stays unchanged.

Triggers: successful public or invited signup, new job application (listing owner and applicant), successful password change. Messages are transactional, not marketing. No private project data is sent. Delivery is best effort via waitUntil; errors are logged without recipient details. Missing configuration disables email without blocking the app. No delivery queue, retry, verification or preference UI yet. Email typography uses Arial fallback for client compatibility. Test with accounts you control before launch.
