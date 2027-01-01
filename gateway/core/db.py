"""PostgreSQL connection helper and voxora_v2 schema initialization."""
from __future__ import annotations

import psycopg

from .config import DATA_DIR, setting


def db() -> psycopg.Connection:
    db_url = setting("DATABASE_URL")
    if db_url:
        return psycopg.connect(db_url)
    return psycopg.connect(
        host=str(DATA_DIR),
        port=55432,
        user="voxora",
        dbname="postgres",
        connect_timeout=4,
    )


def init_schema() -> None:
    with db() as c:
        c.execute("CREATE SCHEMA IF NOT EXISTS voxora_v2")
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.users (
                id uuid PRIMARY KEY,
                email text UNIQUE NOT NULL,
                canonical_email text NOT NULL,
                full_name text NOT NULL DEFAULT '',
                password_hash text NOT NULL,
                tier text NOT NULL DEFAULT 'standard',
                email_verified boolean NOT NULL DEFAULT false,
                approved boolean NOT NULL DEFAULT false,
                product_slots int NOT NULL DEFAULT 3,
                created_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute("ALTER TABLE voxora_v2.users ADD COLUMN IF NOT EXISTS email_verified boolean NOT NULL DEFAULT false")
        c.execute("ALTER TABLE voxora_v2.users ADD COLUMN IF NOT EXISTS full_name text NOT NULL DEFAULT ''")
        c.execute("ALTER TABLE voxora_v2.users ADD COLUMN IF NOT EXISTS approved boolean NOT NULL DEFAULT true")
        c.execute("ALTER TABLE voxora_v2.users ALTER COLUMN approved SET DEFAULT false")
        c.execute("ALTER TABLE voxora_v2.users ADD COLUMN IF NOT EXISTS product_slots int NOT NULL DEFAULT 3")
        c.execute("ALTER TABLE voxora_v2.users ALTER COLUMN product_slots SET DEFAULT 3")
        c.execute("UPDATE voxora_v2.users SET product_slots = 3 WHERE product_slots < 3")
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.product_slot_orders (
                id uuid PRIMARY KEY,
                user_id uuid NOT NULL REFERENCES voxora_v2.users(id) ON DELETE CASCADE,
                amount_paise int NOT NULL DEFAULT 5000,
                currency text NOT NULL DEFAULT 'INR',
                state text NOT NULL DEFAULT 'created',
                gateway_order_id text,
                payment_ref text,
                created_at timestamptz NOT NULL DEFAULT now(),
                updated_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.pending_signups (
                email text PRIMARY KEY,
                canonical_email text NOT NULL,
                full_name text NOT NULL DEFAULT '',
                password_hash text NOT NULL,
                device_id text NOT NULL DEFAULT '',
                ip_addr text NOT NULL DEFAULT '',
                expires_at timestamptz NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.email_otps (
                email text PRIMARY KEY,
                code_hash text NOT NULL,
                expires_at timestamptz NOT NULL,
                attempts int NOT NULL DEFAULT 0,
                created_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.sessions (
                token_hash text PRIMARY KEY,
                user_id uuid NOT NULL REFERENCES voxora_v2.users(id) ON DELETE CASCADE,
                device_id text NOT NULL DEFAULT '',
                ip_addr text NOT NULL DEFAULT '',
                expires_at timestamptz NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.device_tokens (
                device_id text PRIMARY KEY,
                first_user_id uuid REFERENCES voxora_v2.users(id) ON DELETE SET NULL,
                account_count int NOT NULL DEFAULT 1,
                last_ip text NOT NULL DEFAULT '',
                created_at timestamptz NOT NULL DEFAULT now(),
                updated_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.products (
                id uuid PRIMARY KEY,
                user_id uuid NOT NULL REFERENCES voxora_v2.users(id) ON DELETE CASCADE,
                name text NOT NULL,
                description text NOT NULL DEFAULT '',
                status text NOT NULL DEFAULT 'photos_needed',
                confirmed boolean NOT NULL DEFAULT false,
                created_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.product_photos (
                id uuid PRIMARY KEY,
                product_id uuid NOT NULL REFERENCES voxora_v2.products(id) ON DELETE CASCADE,
                filename text NOT NULL,
                angle text NOT NULL,
                azimuth_deg real,
                elevation_deg real,
                storage_key text NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute("ALTER TABLE voxora_v2.product_photos ADD COLUMN IF NOT EXISTS mask_key text")
        c.execute("ALTER TABLE voxora_v2.product_photos ADD COLUMN IF NOT EXISTS mask_approved boolean NOT NULL DEFAULT false")
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.capture_sessions (
                token text PRIMARY KEY,
                product_id uuid NOT NULL REFERENCES voxora_v2.products(id) ON DELETE CASCADE,
                user_id uuid NOT NULL REFERENCES voxora_v2.users(id) ON DELETE CASCADE,
                status text NOT NULL DEFAULT 'active',
                captured_count int NOT NULL DEFAULT 0,
                expires_at timestamptz NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute("ALTER TABLE voxora_v2.capture_sessions ADD COLUMN IF NOT EXISTS requested_shot text")
        c.execute("ALTER TABLE voxora_v2.capture_sessions ADD COLUMN IF NOT EXISTS session_state text NOT NULL DEFAULT 'awaiting_shot'")
        c.execute("ALTER TABLE voxora_v2.capture_sessions ADD COLUMN IF NOT EXISTS shot_plan jsonb")
        c.execute("ALTER TABLE voxora_v2.capture_sessions ADD COLUMN IF NOT EXISTS shot_index int NOT NULL DEFAULT 0")
        c.execute("ALTER TABLE voxora_v2.capture_sessions ADD COLUMN IF NOT EXISTS detected_type text")
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.product_builder_state (
                product_id uuid PRIMARY KEY REFERENCES voxora_v2.products(id) ON DELETE CASCADE,
                history jsonb NOT NULL DEFAULT '[]'::jsonb,
                spec jsonb NOT NULL DEFAULT '{}'::jsonb,
                requested_shot text,
                progress_pct int NOT NULL DEFAULT 0,
                updated_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.product_profiles (
                product_id uuid PRIMARY KEY REFERENCES voxora_v2.products(id) ON DELETE CASCADE,
                details jsonb NOT NULL,
                updated_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.product_models (
                product_id uuid PRIMARY KEY REFERENCES voxora_v2.products(id) ON DELETE CASCADE,
                quality text NOT NULL,
                storage_key text NOT NULL,
                details jsonb NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.projects (
                id uuid PRIMARY KEY,
                user_id uuid NOT NULL REFERENCES voxora_v2.users(id) ON DELETE CASCADE,
                name text NOT NULL,
                product_id uuid REFERENCES voxora_v2.products(id) ON DELETE SET NULL,
                product_verified boolean NOT NULL DEFAULT false,
                status text NOT NULL DEFAULT 'draft',
                created_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.briefs (
                project_id uuid PRIMARY KEY REFERENCES voxora_v2.projects(id) ON DELETE CASCADE,
                video_type text NOT NULL DEFAULT '',
                duration_seconds int NOT NULL DEFAULT 15,
                theme text NOT NULL DEFAULT '',
                audience text NOT NULL DEFAULT '',
                goal text NOT NULL DEFAULT '',
                slots jsonb NOT NULL DEFAULT '{}'::jsonb,
                understanding_pct int NOT NULL DEFAULT 0,
                updated_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.story_messages (
                id bigserial PRIMARY KEY,
                project_id uuid NOT NULL REFERENCES voxora_v2.projects(id) ON DELETE CASCADE,
                role text NOT NULL,
                content text NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.storyboards (
                project_id uuid PRIMARY KEY REFERENCES voxora_v2.projects(id) ON DELETE CASCADE,
                storyboard_hash text NOT NULL,
                content jsonb NOT NULL,
                updated_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.jobs (
                id uuid PRIMARY KEY,
                kind text NOT NULL,
                ref_id uuid NOT NULL,
                user_id uuid NOT NULL REFERENCES voxora_v2.users(id) ON DELETE CASCADE,
                state text NOT NULL DEFAULT 'queued',
                payload jsonb NOT NULL DEFAULT '{}'::jsonb,
                result jsonb,
                error text,
                created_at timestamptz NOT NULL DEFAULT now(),
                updated_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS voxora_v2.production_orders (
                project_id uuid PRIMARY KEY REFERENCES voxora_v2.projects(id) ON DELETE CASCADE,
                storyboard_hash text NOT NULL,
                state text NOT NULL,
                amount_paise int NOT NULL,
                currency text NOT NULL DEFAULT 'INR',
                generator text NOT NULL,
                preview_key text,
                final_key text,
                details jsonb,
                issue text,
                payment_ref text,
                gateway_order_id text,
                created_at timestamptz NOT NULL DEFAULT now(),
                updated_at timestamptz NOT NULL DEFAULT now()
            )"""
        )
        # Mark interrupted jobs as failed on clean startup
        c.execute(
            "UPDATE voxora_v2.jobs SET state='failed', error='Server restarted during processing.', updated_at=now() "
            "WHERE state IN ('queued','running')"
        )
        c.execute(
            "UPDATE voxora_v2.production_orders SET state='failed', issue='Server restarted during rendering.', updated_at=now() "
            "WHERE state IN ('queued','rendering')"
        )

        c.execute("""UPDATE voxora_v2.production_orders SET state=CASE WHEN details ? 'plan' THEN 'production' ELSE 'submitted' END,
            issue='Preparation interrupted. Retry approval.', updated_at=now()
            WHERE state='preparing'""")
