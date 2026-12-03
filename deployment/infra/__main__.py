"""Small zonal GKE cluster, following the course's Pulumi + Workload Identity setup."""

import pulumi
import pulumi_gcp as gcp

config = pulumi.Config()
project = gcp.config.project
region = gcp.config.region
zone = gcp.config.zone
prefix = "trialmatch-ms5"

network = gcp.compute.Network(prefix, name=prefix, auto_create_subnetworks=False)
subnet = gcp.compute.Subnetwork(
    prefix,
    name=prefix,
    network=network.id,
    region=region,
    ip_cidr_range="10.52.0.0/20",
    private_ip_google_access=True,
)
router = gcp.compute.Router(prefix, name=prefix, network=network.id, region=region)
nat = gcp.compute.RouterNat(
    prefix,
    name=prefix,
    router=router.name,
    region=region,
    nat_ip_allocate_option="AUTO_ONLY",
    source_subnetwork_ip_ranges_to_nat="ALL_SUBNETWORKS_ALL_IP_RANGES",
)
node_sa = gcp.serviceaccount.Account(
    "nodes", account_id="trialmatch-gke-nodes", display_name="TrialMatch GKE nodes"
)
node_roles = [
    gcp.projects.IAMMember(
        f"nodes-{role.rsplit('.', 1)[-1]}",
        project=project,
        role=role,
        member=node_sa.email.apply(lambda email: f"serviceAccount:{email}"),
    )
    for role in (
        "roles/logging.logWriter",
        "roles/monitoring.metricWriter",
        "roles/monitoring.viewer",
        "roles/artifactregistry.reader",
    )
]
cluster = gcp.container.Cluster(
    prefix,
    name=prefix,
    location=zone,
    network=network.id,
    subnetwork=subnet.id,
    remove_default_node_pool=True,
    initial_node_count=1,
    deletion_protection=True,
    networking_mode="VPC_NATIVE",
    ip_allocation_policy=gcp.container.ClusterIpAllocationPolicyArgs(),
    release_channel=gcp.container.ClusterReleaseChannelArgs(channel="REGULAR"),
    private_cluster_config=gcp.container.ClusterPrivateClusterConfigArgs(
        enable_private_nodes=True,
        enable_private_endpoint=False,
        master_ipv4_cidr_block="172.20.0.0/28",
    ),
    workload_identity_config=gcp.container.ClusterWorkloadIdentityConfigArgs(
        workload_pool=f"{project}.svc.id.goog"
    ),
    gateway_api_config=gcp.container.ClusterGatewayApiConfigArgs(channel="CHANNEL_STANDARD"),
    opts=pulumi.ResourceOptions(depends_on=[nat, *node_roles]),
)
pool = gcp.container.NodePool(
    "application",
    name="application",
    cluster=cluster.name,
    location=zone,
    node_count=config.get_int("nodeCount") or 1,
    node_config=gcp.container.NodePoolNodeConfigArgs(
        machine_type=config.get("machineType") or "e2-standard-4",
        disk_size_gb=30,
        disk_type="pd-standard",
        image_type="COS_CONTAINERD",
        service_account=node_sa.email,
        oauth_scopes=["https://www.googleapis.com/auth/cloud-platform"],
        workload_metadata_config=gcp.container.NodePoolNodeConfigWorkloadMetadataConfigArgs(
            mode="GKE_METADATA"
        ),
    ),
    management=gcp.container.NodePoolManagementArgs(auto_repair=True, auto_upgrade=True),
)
# Bind just this Kubernetes account to the existing application identity.
identity = gcp.serviceaccount.IAMMember(
    "api-identity",
    service_account_id=f"projects/{project}/serviceAccounts/trialmatch-api@{project}.iam.gserviceaccount.com",
    role="roles/iam.workloadIdentityUser",
    member=f"serviceAccount:{project}.svc.id.goog[trialmatch/api]",
    opts=pulumi.ResourceOptions(depends_on=[cluster]),
)
address = gcp.compute.GlobalAddress("public", name=f"{prefix}-public")
pulumi.export("cluster", cluster.name)
pulumi.export("zone", cluster.location)
pulumi.export("publicAddressName", address.name)
pulumi.export("publicIP", address.address)
pulumi.export("nodePool", pool.name)

# Immutable snapshots only: this identity cannot overwrite or delete objects here.
gcp.storage.BucketIAMMember(
    "index-snapshots",
    bucket="trialmatch-ac215-yixiao-ms3",
    role="roles/storage.objectCreator",
    member=f"serviceAccount:trialmatch-api@{project}.iam.gserviceaccount.com",
    condition=gcp.storage.BucketIAMMemberConditionArgs(
        title="TrialMatchMS5IndexSnapshots",
        expression="resource.name.startsWith('projects/_/buckets/trialmatch-ac215-yixiao-ms3/objects/ms5/indexes/')",
    ),
)

# CI publishes releases and deploys applications, but does not manage infrastructure.
ci = gcp.serviceaccount.Account(
    "ci", account_id="trialmatch-ci", display_name="TrialMatch GitHub deployment"
)
ci_member = ci.email.apply(lambda email: f"serviceAccount:{email}")
for role in (
    "roles/container.developer",
    "roles/artifactregistry.writer",
    "roles/aiplatform.user",
    "roles/cloudbuild.builds.editor",
    "roles/serviceusage.serviceUsageConsumer",
):
    gcp.projects.IAMMember(f"ci-{role.split('/')[1]}", project=project, role=role, member=ci_member)
gcp.storage.BucketIAMMember(
    "ci-release-read",
    bucket="trialmatch-ac215-yixiao-ms3",
    role="roles/storage.objectViewer",
    member=ci_member,
)
gcp.storage.BucketIAMMember(
    "ci-release-write",
    bucket="trialmatch-ac215-yixiao-ms3",
    role="roles/storage.objectAdmin",
    member=ci_member,
    condition=gcp.storage.BucketIAMMemberConditionArgs(
        title="TrialMatchCIOutputs",
        expression="resource.name.startsWith('projects/_/buckets/trialmatch-ac215-yixiao-ms3/objects/ms5/') || resource.name.startsWith('projects/_/buckets/trialmatch-ac215-yixiao-ms3/objects/builds/source/')",
    ),
)
for account in ("trialmatch-build", "trialmatch-pipeline"):
    gcp.serviceaccount.IAMMember(
        f"ci-{account}",
        service_account_id=f"projects/{project}/serviceAccounts/{account}@{project}.iam.gserviceaccount.com",
        role="roles/iam.serviceAccountUser",
        member=ci_member,
    )
pulumi.export("ciAccount", ci.email)
gcp.storage.BucketIAMMember(
    "ci-dvc-read",
    bucket="trialmatch-ac215-yixiao-dvc",
    role="roles/storage.objectViewer",
    member=ci_member,
)
gcp.storage.BucketIAMMember(
    "ci-bucket-metadata",
    bucket="trialmatch-ac215-yixiao-ms3",
    role="roles/storage.legacyBucketReader",
    member=ci_member,
)
