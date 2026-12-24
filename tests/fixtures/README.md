Written by hand from the shape of real answers. Every identifier and name is invented.

The two `ssl_certificate_*.json` hold certificates generated for these tests, for names
under `example.com`. Their private keys were not kept.

A few entries follow the published specification only, because no real answer with them
was available: `prismcentral_backup_targets.json`, the overlay subnet of
`network_subnets.json`, and the disks that are not normal in `hardware_disks.json`.

`network_subnet_1.json`, `network_subnet_4.json` and `network_subnet_5.json` are written by
hand: the subnet of `network_subnets.json` with an `ipUsage` in the shape a Prism Central
answered. The figures are made up and the address range of a pool is left out.

In `resilience_clusters.json`, the cluster that is not well (`cluster-c`: operation mode
READ_ONLY, current fault tolerance below the desired one) follows the published
specification only. Of the Prism Central entry, only its function, the missing
`operationMode` and the fault tolerance of 0 were seen on a real system. `clusters.json` and
`capacity_clusters.json` hold the first two entries of that file.

`storage_containers_settings.json` and the two `storage_container_stats_*.json` are written
by hand in the shape a Prism Central answered. `onDiskDedup: "POST_PROCESS"` and
`isSoftwareEncryptionEnabled: true` follow the specification only.

`licensing_licenses_consumption.json` is `licensing_licenses.json` with the
`consumptionDetails` a Prism Central adds when asked with `$expand=consumptionDetails`,
written by hand in the shape of a real answer. The quantities are made up.

`iam_directory_services.json`, `iam_user_groups.json`, `iam_roles.json` and
`iam_authorization_policies.json` are written by hand in the shape a Prism Central answered.
The `serviceAccount` of the directory service is left out on purpose: it holds a user name
and a password field. The role that is not system defined and the policy of type
`USER_DEFINED` follow the specification only.

`monitoring_events.json` and `monitoring_email_config.json` are written by hand in the
shape a Prism Central answered. The event without a cluster and without classifications,
and the event of a cluster with no known name, are made up. A transport status other than
`SUCCESS` and a tunnel status other than `DISABLED` were not seen on a real system: the
tests take `FAILED` from the specification.

The hosts of `capacity_hosts.json` carry the fields of a host a Prism Central answered,
with invented values: model, serial numbers, CPU model, hypervisor name and state, boot
time, addresses under 192.0.2.0/24 and an IPMI block that no collector may publish. The
hypervisor of `host-2` that is `DISCONNECTED` and in `ENTERED_MAINTENANCE_MODE`, its
controller VM in maintenance mode and its secure boot follow the specification only. So
does the `upgradeStatus` `FAILED` of `cluster-c` in `resilience_clusters.json`: only
`SUCCEEDED` was seen.

`network_controllers.json`, `network_uplink_bonds.json` and `lifecycle_config.json` are
written by hand in the shape a Prism Central answered. On the real system every status and
state of the network controller was UP, every uplink bond was BALANCE_TCP with the LACP
status NEGOTIATED, and the LCM settings held one object. The DEGRADED and DOWN states, and
the ACTIVE_BACKUP bond with the LACP status NIL, follow the specification only.

`lifecycle_histories.json`, `lifecycle_status.json` and `lifecycle_bundles.json` are
written by hand in the shape a Prism Central answered. On the real system the operations
were INVENTORY, UPGRADE and UPLOAD with the status SUCCEEDED or FAILED, every bundle was of
the type SOFTWARE and `inProgressOperation` was an empty object. Its `operationType`, the
value `NONE` and the other types and statuses follow the specification only: the tests
give them to the functions directly. `createdTime` of a bundle is returned but is not in
the specification, and no collector reads it. The operation of a cluster with no known
name is made up.

`licensing_eula.json` and `network_ipfix_exporters.json` are written by hand in the shape a
Prism Central answered. The real agreement had at least one acceptance. Each came with an
`acceptedBy` block that names a person, a company and a job title: it is left out on
purpose, and the text of the agreement is replaced by a few words. An agreement with an
empty list of acceptances was not seen: the tests take it from the specification. The
exporter had the protocol TLS_TCP and scopes of type PC. It came without `collectorIp`
and `exportRateLimitPerNodeBps`, which the specification lists.

`vms_anti_affinity_policies.json`, `vms_image_placement_policies.json`,
`prismcentral_categories.json`, `prismcentral_report_configs.json` and
`hardware_pcie_devices.json` are written by hand in the shape a Prism Central answered.
On the real system every image placement policy was SOFT and ACTIVE, every report
definition was system defined, and every PCIe device was a NETWORK_CONTROLLER in the
state HOST_USED. The HARD and SUSPENDED policy, the report definition that is not system
defined, the other device types and states and the `ownerVmExtId` of a device follow the
specification only. The anti-affinity policy with an empty list of VMs, the policy of a cluster with no known
name and the device of a host with no known name are made up. The
`maxPartitions` of a PCIe device is in the answer and not in the published specification:
no collector reads it.

The fixtures of the batch of 2026-12-23 (object stores, cluster settings, disk statistics,
Files settings, products, registrations, VMs of a policy, allowances, routes, groups, BGP
routes, user-defined alert policies) are written by hand from the field names of the real
answers. Their values and names are made up.
