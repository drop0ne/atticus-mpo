# ATTICUS build versioning

The native reconstruction begins at **5.1.0b1**. PR #107 delivered Qt Bridge Step on the preceding 5.0.1 build. Each subsequent program-changing increment advances the application version once. Retries and fixes within the same undelivered PR can keep its proposed version.

## Build identity

| Surface | Value or source |
| --- | --- |
| Distribution and installed wheel metadata | `pyproject.toml`, `project.version`, in canonical PEP 440 form |
| Runtime and UI | `core.types.APP_VERSION`, the distribution version with a leading `v` |
| Root module | `__version__` matches the distribution and `APP_VERSION` matches the runtime |
| CLI, window titles and About | Display the runtime version. Both installed launchers support `--version` before desktop initialization. |

The embedded framework has its own `FRAMEWORK_VERSION`. SQLite migrations govern `SCHEMA_VERSION`. MPO packets identify their own specification version.

## Advancing an increment

1. Pin the actual `release-candidate` base. The native Bridge Auto increment advances 5.1.0b1 to 5.1.0b2. The subsequent detached worker increment advances 5.1.0b2 to 5.1.0b3. After PR #110 merged, R4 advances 5.1.0b3 to 5.1.0b4 as a corrective prerelease. The R5 correction after PR #111 advances 5.1.0b4 to 5.1.0b5. Use the live base version when assigning the next build.
2. Synchronize the package, root module, runtime constants and current baseline references. Historical observations and fixture versions keep the build recorded at the time.
3. Record the class (prerelease, patch, minor or major), previous and proposed versions, reason, base and reviewed head in the PR. Record the actual merge separately. Release publication requires the operator's release decision.
4. Run the version gate and consistency tests from the repository root using the project interpreter. Supply the full base commit SHA.

```sh
python scripts/check_build_version.py BASE_COMMIT_SHA
python -m pytest tests/test_version_metadata.py
python main.py --version
```

The Build version workflow runs on PRs targeting `release-candidate`. It compares the proposed merge tree against its GitHub PR base, including deleted or renamed program files. Changes to application packages, root Python modules, the Windows installer, interpreter pin, distribution metadata or build inputs require a higher PEP 440 version. Documentation, test-only and developer-tool edits can retain the existing version. Downgrades fail the gate.

For installed-wheel acceptance, run `atticus --version` and `workbench --version` outside the checkout in a clean wheel environment, compare to `importlib.metadata.version("atticus")`, and verify the Qt title and About display. A passing build gate records a build identity independently of release publication.
