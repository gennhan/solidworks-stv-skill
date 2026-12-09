# Security Policy

## Supported Versions

Security fixes prioritize the latest CAD Studio release on GitHub Releases and the `main` branch.

## Reporting a Vulnerability

Please use GitHub Security Advisories to privately report vulnerabilities that could lead to credential exposure, arbitrary file writes, command injection, approval bypass, or uncontrolled CAD automation. Do not attach API keys, proprietary company drawings, task queues, or raw logs to public Issues.

## Trust Boundaries

- CAD Studio does not store AI API keys; authentication is managed by the configured Agent CLI or CC Switch.
- CAD writes, cross-directory writes, external network access, file deletion, and Git pushes are treated as high-risk capabilities and require policy gating.
- AI outputs never replace a mechanical engineer's review of dimensions, tolerances, materials, loads, safety factors, and manufacturing release.
- Open-source community builds do not currently include commercial Authenticode signing; verify the GitHub Release SHA-256 checksum after downloading.
