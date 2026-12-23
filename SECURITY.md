# Security

*Resumen en español al final.*

## Reporting a vulnerability

**Report it privately**, not in a public issue: open the **Security** tab of this repository and
click **Report a vulnerability**
([how it works](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)).
There is no security email address.

Include what an attacker can do, the steps to reproduce it, and the version (`bandeja --version`).
Do not include real credentials or other people's data. This is a small independent project: there is
no bounty and no guaranteed response time.

## Scope

In scope: the code in this repository, for example getting past the login or CSRF protection,
reaching the server from outside when remote access is off, a session bypassing a deny rule,
exposure of stored keys, or data sent without consent.

Out of scope: vulnerabilities in Claude Code or other third-party tools (report them to their
maintainers), and what follows by design from the documented behaviour: whoever signs in can run
commands on the computer, and Claude Code works in `auto` permission mode with your user account
(its permission rules are not a sandbox).

## Supported versions

Only the latest version on the `main` branch gets fixes.

---

## En español

Avisa **en privado** con el botón **Report a vulnerability** de la pestaña Security del repositorio;
no abras una incidencia pública (no hay correo de seguridad). Cuenta qué se puede hacer, cómo
reproducirlo y la versión, sin claves ni datos reales. Entra en el alcance el código de este
repositorio; no lo que es el funcionamiento documentado (quien entra puede ejecutar órdenes en el
equipo) ni fallos de herramientas de terceros. Solo se arregla la última versión de `main`.
