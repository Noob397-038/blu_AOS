# App keys Blu AOS trusts (docs/contract/README.md, "Keys")

Each file is an app key's public half, named `<key id>.pub` (`python3 -m bluaos.appkg keyid FILE`). Release keys sit
here; build machines' TEST keys in `test/`, trusted only by a Blu AOS built with a TEST key. Private keys are never in
any repository.

| Key id | Whose | Kind |
|---|---|---|
| cec73f8324e2d001 | blu2 (Builder 2), 4 Nov 2026 | test |
