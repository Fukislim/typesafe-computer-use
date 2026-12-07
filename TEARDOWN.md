# Teardown

Everything this project can create outside the repository, and how to remove it.

## Google Cloud (OSWorld machine)

`scripts/osworld-gcp up` applies `infra/gcp`: a Compute Engine instance with its disk, a firewall
rule for SSH, a Cloud Router with Cloud NAT, a nightly stop schedule with the IAM grant it needs,
and, when `billing_account` is set, a billing budget. It also enables the OS Login API, and the IAP
and Billing Budgets APIs when used.

```
scripts/osworld-gcp down
```

This runs `terraform destroy` and removes every resource above. The enabled APIs stay on, because
other things in the project may use them; disable them in the console if nothing else does.
`.osworld/gcp.json` and `infra/gcp/terraform.tfstate*` are local and gitignored.

## Docker (sandbox)

`scripts/sandbox up` builds the image `typesafe-computer-use-sandbox` and creates the compose
project of the same name with the volumes `venv` and `uv-cache`.

```
scripts/sandbox destroy
```

## Local OSWorld checkout

`scripts/osworld setup` clones OSWorld and its virtual environment into `.osworld/` (gitignored).
OSWorld's own Docker provider pulls its VM image; remove it with `docker image ls` and
`docker image rm`.

```
rm -rf .osworld
```

## PyPI publishing

Publishing needs two things outside the repository, created by hand once:

- A `pypi` environment in the GitHub repository settings (Settings > Environments), which
  `.github/workflows/publish.yml` runs in. Remove it there.
- A trusted publisher on PyPI for this repository, workflow `publish.yml` and environment
  `pypi` (the project's Publishing settings on pypi.org, or a pending publisher before the first
  release). Remove it there. A version once published stays on PyPI; it can only be yanked.
