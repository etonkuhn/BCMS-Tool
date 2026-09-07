-- BCM Tool schema: Site Risk Assessment + Business Impact Analysis (BIA)
-- Mirrors the structure of the existing "BIA Cape Town.xlsx" (site risk assessment)
-- and "Sample_2_BIA.xlsx" (process-based BIA) templates.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    address TEXT,
    is_production_site TEXT DEFAULT 'No',   -- 'Yes' / 'No'
    assessment_date TEXT,
    completed_by TEXT,
    participants TEXT,
    key_site_functions TEXT,
    total_headcount INTEGER,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- One row per threat in a site's risk register (Threats and Impacts + Recovery Strategy, joined)
CREATE TABLE IF NOT EXISTS site_threats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    category TEXT,
    description TEXT,
    likelihood_score INTEGER NOT NULL DEFAULT 3,      -- 1-5
    impact_operational INTEGER NOT NULL DEFAULT 1,    -- 1-5
    impact_regulatory INTEGER NOT NULL DEFAULT 1,     -- 1-5
    impact_financial INTEGER NOT NULL DEFAULT 1,      -- 1-5
    impact_reputational INTEGER NOT NULL DEFAULT 1,   -- 1-5
    impact_people INTEGER NOT NULL DEFAULT 1,         -- 1-5
    rto TEXT,
    recovery_strategy TEXT,
    assumptions_dependencies TEXT,
    internal_stakeholders TEXT,
    external_stakeholders TEXT,
    sort_order INTEGER DEFAULT 0
);

-- Freeform escalation notes per role/area (e.g. SOC, IC, SERVER)
CREATE TABLE IF NOT EXISTS site_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    area TEXT,
    note TEXT
);

-- Headcount breakdown per site (department / role / count)
CREATE TABLE IF NOT EXISTS site_roles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    department TEXT,
    role TEXT,
    headcount INTEGER
);

-- Process-based Business Impact Analysis document (one per legal entity / business unit grouping)
CREATE TABLE IF NOT EXISTS bias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_name TEXT NOT NULL,
    template_version TEXT,
    confidentiality TEXT DEFAULT 'CONFIDENTIAL',
    site_id INTEGER REFERENCES sites(id),
    source_file TEXT,  -- import provenance marker; entity_name is user-editable so isn't a safe re-import key
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS bia_stakeholders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bia_id INTEGER NOT NULL REFERENCES bias(id) ON DELETE CASCADE,
    name TEXT,
    role TEXT,
    department TEXT,
    review_date TEXT
);

CREATE TABLE IF NOT EXISTS bia_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bia_id INTEGER NOT NULL REFERENCES bias(id) ON DELETE CASCADE,
    version TEXT,
    version_date TEXT,
    changed_by TEXT,
    comments TEXT
);

-- Critical process register (BIA CORE + Supporting Details, joined)
CREATE TABLE IF NOT EXISTS bia_processes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bia_id INTEGER NOT NULL REFERENCES bias(id) ON DELETE CASCADE,
    business_unit TEXT,
    process_name TEXT,
    process_owner TEXT,
    rto TEXT,
    rpo TEXT,
    mtpd TEXT,
    recovery_strategy_summary TEXT,
    internal_dependencies TEXT,
    external_dependencies TEXT,
    critical_time_frames TEXT,
    critical_systems TEXT,
    system_owners TEXT,
    wfh_capability TEXT,   -- 'Yes' / 'No' / 'Partial'
    sort_order INTEGER DEFAULT 0
);

-- Master lookup of critical applications/systems, used for autocomplete
CREATE TABLE IF NOT EXISTS systems_master (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL
);

-- Business Continuity Plan: one per site, built on top of that site's threat/risk register
CREATE TABLE IF NOT EXISTS bcps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id INTEGER NOT NULL UNIQUE REFERENCES sites(id) ON DELETE CASCADE,
    plan_owner TEXT,
    alternate_owner TEXT,
    scope_text TEXT,
    communication_channel TEXT,
    review_approval_text TEXT,
    current_version TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS bcp_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bcp_id INTEGER NOT NULL REFERENCES bcps(id) ON DELETE CASCADE,
    revision TEXT,
    revision_date TEXT,
    changed_by TEXT,
    comments TEXT
);

-- Management team / key internal contacts for incident escalation
CREATE TABLE IF NOT EXISTS bcp_contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bcp_id INTEGER NOT NULL REFERENCES bcps(id) ON DELETE CASCADE,
    team_member TEXT,
    role TEXT,
    contact_details TEXT
);

-- Department -> key functions breakdown for the site
CREATE TABLE IF NOT EXISTS bcp_site_functions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bcp_id INTEGER NOT NULL REFERENCES bcps(id) ON DELETE CASCADE,
    department TEXT,
    functions_text TEXT
);

-- "Managing an Incident" agenda / task checklist
CREATE TABLE IF NOT EXISTS bcp_incident_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bcp_id INTEGER NOT NULL REFERENCES bcps(id) ON DELETE CASCADE,
    step_label TEXT,
    task_description TEXT,
    who TEXT,
    sort_order INTEGER DEFAULT 0
);

-- Key supplier contacts + emergency services (category distinguishes the two)
CREATE TABLE IF NOT EXISTS bcp_supplier_contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bcp_id INTEGER NOT NULL REFERENCES bcps(id) ON DELETE CASCADE,
    category TEXT DEFAULT 'Supplier',
    vendor TEXT,
    service_type TEXT,
    contact_person TEXT,
    contact_details TEXT
);

CREATE TABLE IF NOT EXISTS bcp_abbreviations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bcp_id INTEGER NOT NULL REFERENCES bcps(id) ON DELETE CASCADE,
    abbreviation TEXT,
    meaning TEXT
);

-- Quick-reference decision-flow steps (some BCPs include a "Pocket Guide"; not all sites have one)
CREATE TABLE IF NOT EXISTS bcp_pocket_guide_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bcp_id INTEGER NOT NULL REFERENCES bcps(id) ON DELETE CASCADE,
    step_label TEXT,
    left_text TEXT,
    right_text TEXT,
    sort_order INTEGER DEFAULT 0
);

-- "Incident Actions to be followed" checkpoint flow (Events/Trigger/Process/Output per checkpoint);
-- some BCPs include this diagram alongside or instead of the Pocket Guide steps above.
CREATE TABLE IF NOT EXISTS bcp_incident_flow (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bcp_id INTEGER NOT NULL REFERENCES bcps(id) ON DELETE CASCADE,
    checkpoint_label TEXT,
    event_text TEXT,
    trigger_text TEXT,
    process_text TEXT,
    output_text TEXT,
    color TEXT,
    sort_order INTEGER DEFAULT 0
);

-- Test & Exercise: a site's BCP can be tested repeatedly over time, so this is many-per-site
CREATE TABLE IF NOT EXISTS test_exercises (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
    plan_name TEXT,
    test_date TEXT,
    test_facilitator TEXT,
    plan_owner TEXT,
    change_control_no TEXT,
    strategy_details_confirmed TEXT,
    risk_level TEXT,
    method_complexity TEXT,
    method_type TEXT,
    method_description TEXT,
    scenario_notes TEXT,
    planned_strategy_followed TEXT,
    start_time TEXT,
    end_time TEXT,
    rto_met TEXT,
    test_level_achieved TEXT,
    test_successful TEXT,
    lessons_learned_text TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS test_exercise_attendees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exercise_id INTEGER NOT NULL REFERENCES test_exercises(id) ON DELETE CASCADE,
    name TEXT,
    division TEXT,
    contact_number TEXT
);

CREATE TABLE IF NOT EXISTS test_exercise_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exercise_id INTEGER NOT NULL REFERENCES test_exercises(id) ON DELETE CASCADE,
    description TEXT,
    remediate_action TEXT,
    responsible_person TEXT,
    due_date TEXT
);

-- Crisis Management Plan: group-wide (not site-scoped), e.g. "Derivco Holdings Ltd."
CREATE TABLE IF NOT EXISTS crisis_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_name TEXT NOT NULL,
    current_version TEXT,
    purpose_scope_text TEXT,
    activation_text TEXT,
    information_sharing_text TEXT,
    unaffected_employees_text TEXT,
    close_evaluation_text TEXT,
    ownership_text TEXT,
    review_text TEXT,
    approval_text TEXT,
    branding_guidance_text TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS crisis_plan_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL REFERENCES crisis_plans(id) ON DELETE CASCADE,
    revision TEXT,
    revision_date TEXT,
    changed_by TEXT,
    comments TEXT
);

-- Crisis Management Team roster (names, direct contact details, responsibility)
CREATE TABLE IF NOT EXISTS crisis_team_contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL REFERENCES crisis_plans(id) ON DELETE CASCADE,
    name TEXT,
    role TEXT,
    contact_details TEXT,
    responsibility TEXT
);

-- CMT role -> responsibilities & authority during a crisis
CREATE TABLE IF NOT EXISTS crisis_team_roles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL REFERENCES crisis_plans(id) ON DELETE CASCADE,
    role TEXT,
    responsibilities TEXT,
    key_authority TEXT
);

-- Scenario playbook: crisis type -> initial actions
CREATE TABLE IF NOT EXISTS crisis_scenario_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL REFERENCES crisis_plans(id) ON DELETE CASCADE,
    scenario TEXT,
    initial_actions TEXT,
    sort_order INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS crisis_definitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL REFERENCES crisis_plans(id) ON DELETE CASCADE,
    term TEXT,
    definition TEXT
);

-- P1-P4 severity/response posture guideline
CREATE TABLE IF NOT EXISTS crisis_severity_levels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL REFERENCES crisis_plans(id) ON DELETE CASCADE,
    p_level TEXT,
    response_posture TEXT,
    sort_order INTEGER DEFAULT 0
);

-- Incident log: real events, as opposed to site_threats (hypothetical risk register entries).
-- An incident can affect one site, several sites, or be escalated to Crisis level (Crisis
-- Management Plan activated) - scope and crisis_plan_activated capture that distinction.
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT,
    scope TEXT DEFAULT 'Site',              -- 'Site' / 'Multi-Site' / 'Crisis'
    severity TEXT DEFAULT 'Medium',         -- 'Low' / 'Medium' / 'High' / 'Critical'
    status TEXT DEFAULT 'Open',             -- 'Open' / 'Monitoring' / 'Resolved' / 'Closed'
    description TEXT,
    crisis_plan_activated TEXT DEFAULT 'No', -- 'Yes' / 'No'
    reported_by TEXT,
    reported_at TEXT,
    resolved_at TEXT,
    lessons_learned TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

-- Which site(s) an incident affects (many-to-many: multi-site incidents list more than one row)
CREATE TABLE IF NOT EXISTS incident_sites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE
);

-- Chronological timeline of updates/actions as an incident develops
CREATE TABLE IF NOT EXISTS incident_updates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    update_time TEXT,
    update_text TEXT,
    logged_by TEXT
);
