### Enhancements

* Add `metadata_only=True` to `records_from_conda_urls()` for lockfile inspection and workspace freshness checks without package downloads or cache access. Preserve solved wheel identities and the selected target platform. (#161)
* Add atomic lockfile transcoding through the conda-lock v1 and rattler-lock v6 loaders. (#161)

### Bug fixes

* Validate rattler package references against metadata with the same package-manager type. (#161)
* Accept the standard `manager: pip` value in conda-lock v1 files. (#161)
* Preserve embedded build numbers, including zero, during transcoding. Metadata-only wheel reconstruction requires lockfile regeneration when build numbers are missing. (#161)
