CREATE TABLE accounting_offices (
    company_id bigint PRIMARY KEY REFERENCES companies(id) DEFERRABLE INITIALLY IMMEDIATE
);
CREATE TABLE company_accounting_responsibility (
    company_id bigint PRIMARY KEY REFERENCES companies(id) DEFERRABLE INITIALLY IMMEDIATE,
    office_company_id bigint REFERENCES accounting_offices(company_id) DEFERRABLE INITIALLY IMMEDIATE,
    accountant_id bigint REFERENCES shared_registrations(id) DEFERRABLE INITIALLY IMMEDIATE,
    CHECK (office_company_id IS NOT NULL OR accountant_id IS NOT NULL)
);
