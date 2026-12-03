# Kareero Browser Extension contributor instructions

## Name work by its purpose

Give each feature or change a descriptive name that a reader can understand from this repository alone. Use that vocabulary in branch names, commit subjects and PR titles, and in the names of files, symbols, tests, configuration, workflows, documentation and generated artifacts.

For example, `tests/listing-delivery.test.mjs` tells readers which feature the tests exercise. Keep external task codes, private project names and workstation labels out of these names. Keep task tracking in the issue tracker.

## Check what will be pushed

Before pushing, inspect every outgoing commit, including filenames, comments, examples, generated files and embedded metadata. Replace contributor-specific paths with repository-relative paths or resolve user directories at runtime. Use synthetic data for examples and fixtures. Remove personal names, account names, private email addresses, machine names, credentials and other identifying details from published content, including commit messages and PR text.

Check both the Git author and committer fields. Use a project-facing display name and a project or no-reply email address.
