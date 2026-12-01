# Rundeck trial (rejected)

2026-11-30. Rundeck 5.20 community was tried for one day as a second job runner next to
Semaphore, for the one thing Semaphore's dialog cannot do: tick an arbitrary set of robots.
It worked: a script node source listed the robots from the scan state with tags new/enrolled,
five jobs ran the same playbooks once per ticked node through a wrapper that turned job options
into extra variables, and "0. Scan" and "2. Deploy" were verified through the API.

Leonid rejected it as too heavy for the purpose: a 1.2 GB image (the official image has no
Python or Ansible, both had to be added), a Java service with a minute of startup, an API
bootstrap with Rundeck-specific quirks (the session cookie rotates after the first API call;
a plain job needs Rundeck's own local node next to the robot source), and projects, node
sources, key storage and ACLs that a student would have to understand. The trial files were
removed again; this note is the record.

Semaphore stays. The alternative under consideration is a small front end of our own that
keeps only what the jobs need: a robot table with checkboxes, the four actions, live logs.
