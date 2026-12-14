from marshmallow import Schema, fields


class ImportCreatedSchema(Schema):
    job_id = fields.UUID()
    status = fields.String()


class ImportJobSchema(Schema):
    id = fields.UUID()
    kind = fields.String()
    status = fields.String()  # queued | running | succeeded | failed
    filename = fields.String()
    file_size = fields.Integer()
    total = fields.Integer(attribute="total_rows")
    inserted = fields.Integer(attribute="inserted_rows")
    updated = fields.Integer(attribute="updated_rows")
    skipped = fields.Integer(attribute="skipped_rows")
    rejected = fields.Integer(attribute="rejected_rows")
    error_message = fields.String(allow_none=True)
    created_at = fields.DateTime()
    started_at = fields.DateTime(allow_none=True)
    finished_at = fields.DateTime(allow_none=True)
