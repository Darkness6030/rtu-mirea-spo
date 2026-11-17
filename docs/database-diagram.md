```mermaid
erDiagram
    direction TB
    admins {
        uuid id PK
        varchar(100) login UK
        text password_hash
        varchar(100) display_name
        boolean is_active
        timestamptz created_at
    }
    admin_sessions {
        uuid id PK
        uuid admin_id FK
        char(64) token_hash UK
        timestamptz created_at
        timestamptz expires_at
        timestamptz revoked_at "NULL"
    }
    events {
        uuid id PK
        uuid owner_id FK
        varchar(120) title
        varchar(2000) description
        timestamptz starts_at "NULL"
        timestamptz ends_at "NULL"
        varchar(10) status
        timestamptz created_at
        timestamptz updated_at
    }
    invite_links {
        uuid id PK
        uuid event_id FK
        varchar(100) label
        char(64) token_hash UK
        integer max_visits
        integer used_visits
        timestamptz expires_at "NULL"
        timestamptz revoked_at "NULL"
        timestamptz created_at
    }
    invite_visits {
        uuid id PK
        uuid event_id FK
        uuid invite_link_id FK
        char(64) request_key_hash
        char(64) pass_token_hash UK
        timestamptz opened_at
        timestamptz expires_at
    }
    participants {
        uuid id PK
        uuid event_id FK
        uuid invite_visit_id FK,UK
        varchar(50) display_name
        varchar(10) status
        timestamptz joined_at
        timestamptz updated_at
    }
    participant_sessions {
        uuid id PK
        uuid participant_id FK
        char(64) token_hash UK
        timestamptz created_at
        timestamptz expires_at
        timestamptz revoked_at "NULL"
    }
    tracks {
        uuid id PK
        varchar(20) provider
        text external_id
        text title
        text artist_name "NULL"
        text uploader_name
        text permalink_url
        text artwork_url "NULL"
        bigint duration_ms "NULL"
        varchar(12) availability
        timestamptz fetched_at
    }
    event_tracks {
        uuid id PK
        uuid event_id FK
        uuid track_id FK
        uuid added_by_participant_id FK "NULL"
        uuid added_by_admin_id FK "NULL"
        varchar(200) display_title "NULL"
        varchar(10) status
        timestamptz created_at
        timestamptz updated_at
    }
    voting_rounds {
        uuid id PK
        uuid event_id FK
        integer round_number
        varchar(120) title
        varchar(10) status
        timestamptz created_at
        timestamptz opened_at "NULL"
        timestamptz closed_at "NULL"
    }
    round_tracks {
        uuid id PK
        uuid event_id FK
        uuid round_id FK
        uuid event_track_id FK
        integer position
        boolean is_excluded
        timestamptz excluded_at "NULL"
        text exclusion_reason "NULL"
        text title_snapshot "NULL"
        text artist_snapshot "NULL"
    }
    votes {
        uuid id PK
        uuid event_id FK
        uuid round_track_id FK
        uuid participant_id FK
        varchar(7) value
        integer version
        timestamptz created_at
        timestamptz updated_at
    }
    audit_log {
        uuid id PK
        uuid event_id FK
        uuid actor_admin_id FK "NULL"
        uuid actor_participant_id FK "NULL"
        varchar(80) action
        varchar(40) entity_type
        uuid entity_id
        jsonb before_data "NULL"
        jsonb after_data "NULL"
        text reason "NULL"
        timestamptz created_at
    }
    admins ||--o{ admin_sessions : admin_id
    admins ||--o{ events : owner_id
    events ||--o{ invite_links : event_id
    invite_links ||--o{ invite_visits : invite_link_id
    invite_visits ||--o| participants : invite_visit_id
    events ||--o{ participants : event_id
    participants ||--o{ participant_sessions : participant_id
    tracks ||--o{ event_tracks : track_id
    events ||--o{ event_tracks : event_id
    participants o|--o{ event_tracks : added_by_participant_id
    admins o|--o{ event_tracks : added_by_admin_id
    events ||--o{ voting_rounds : event_id
    voting_rounds ||--o{ round_tracks : round_id
    event_tracks ||--o{ round_tracks : event_track_id
    round_tracks ||--o{ votes : round_track_id
    participants ||--o{ votes : participant_id
    events ||--o{ audit_log : event_id
    admins o|--o{ audit_log : actor_admin_id
    participants o|--o{ audit_log : actor_participant_id
```
