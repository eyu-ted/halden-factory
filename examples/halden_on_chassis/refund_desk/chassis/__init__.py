"""The chassis: the harness-owned skeleton of every product the factory builds.

The builder writes only the product module (facts, rules, replies and its tests) against the API in CHASSIS.md.
Everything that must never go wrong lives here and is the same in every product: the web app (server), calling
the world (world, tools), the store of claimed business keys (store), the money guard (guard), approvals and
background retries (engine), the reader (reader) and policies by version (policy).

The builder may not edit this folder: the gate compares its hash with the harness's own copy.
"""

CHASSIS_VERSION = "1.0.0"
