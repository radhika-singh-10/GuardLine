# Security policy

## Reporting a vulnerability

Do not open a public issue for a suspected security vulnerability. Contact the repository maintainer privately with a description, impact, and reproduction steps. Do not include real prompts, credentials, personal data, or model files in the report. A response timeline will be agreed after triage.

## Deployment expectations

Bind Wardline to localhost unless it is placed behind a TLS reverse proxy. Configure a high-entropy `WARDLINE_API_KEY`, keep model files and hashes in `models.lock.yaml`, and do not commit secrets or user data. The gateway fails closed when safety services fail. Report suspected unsafe passes or key exposure promptly.
