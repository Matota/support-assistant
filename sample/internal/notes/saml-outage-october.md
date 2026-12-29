---
title: Review of the SAML outage in October
groups: [security]
---

On 14 October, single sign-on failed for 11 customers for 3 hours. Our copy of the identity provider's certificate had expired. Nobody was watching the date.

**Workaround we gave:** owners switched on sign-in by email until the new certificate was in place.

**Since then:** an alarm goes off 30 days before a certificate expires. Three customers still use certificates that we cannot see, and their names are in the security register.
