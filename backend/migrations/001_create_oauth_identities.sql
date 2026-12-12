-- Chạy thủ công trên đúng Neon database sau khi được duyệt.
-- Dùng schema public như cấu hình mặc định của ứng dụng.
BEGIN;
SET LOCAL lock_timeout = '5s';

CREATE TABLE IF NOT EXISTS public.oauth_identities (
    provider varchar(16) NOT NULL,
    subject varchar(255) NOT NULL,
    user_id integer NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    PRIMARY KEY (provider, subject),
    CONSTRAINT uq_oauth_identity_user_provider UNIQUE (user_id, provider)
);

COMMIT;
