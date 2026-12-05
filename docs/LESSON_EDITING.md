# Concurrent lesson editing

Obtain the active path version and call `lesson_get` before editing a lesson. Send its
`lesson.content_digest` as `base_content_digest` to `lesson_upsert` alongside `base_version`.
The latter identifies the path, not individual revisions of its lessons.

The first override of a published path lesson still accepts older clients without a digest.
Subsequent changes require the digest of the content that the editor read. A conflict means
the caller must read the latest lesson, reapply the intended changes and resubmit. Never
blindly retry with a newer digest. A read-only reread or an identical save is not an edit.
