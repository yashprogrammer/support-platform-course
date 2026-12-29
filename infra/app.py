"""Everything the platform needs on AWS, as code (AWS CDK).

    uv run python scripts/aws.py deploy        # do not call CDK by hand

Read it from top to bottom: data → queues → budget. The app itself still runs on your laptop.
Nothing here costs money while nobody uses it, except a few cents for storage.
"""
import os
import pathlib

import aws_cdk as cdk
from aws_cdk import Duration, RemovalPolicy
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_dynamodb as ddb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_s3vectors as s3v
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from aws_cdk import aws_sqs as sqs
from constructs import Construct

ROOT = pathlib.Path(__file__).resolve().parents[1]
NAME = os.getenv("PLATFORM_NAME", "support-platform")


class SupportPlatform(cdk.Stack):
    def __init__(self, scope: Construct, name: str, *,
                 budget_usd: int, alarm_email: str, **kw):
        super().__init__(scope, name, **kw)
        gone = {"removal_policy": RemovalPolicy.DESTROY}
        private = {"block_public_access": s3.BlockPublicAccess.BLOCK_ALL, "enforce_ssl": True, **gone}

        # ------------------------------------------------------------ data
        text = lambda n: ddb.Attribute(name=n, type=ddb.AttributeType.STRING)      # noqa: E731
        table = ddb.Table(self, "Table", table_name=NAME, partition_key=text("pk"), sort_key=text("sk"),
                          billing_mode=ddb.BillingMode.PAY_PER_REQUEST, stream=ddb.StreamViewType.NEW_IMAGE,
                          point_in_time_recovery_specification=ddb.PointInTimeRecoverySpecification(
                              point_in_time_recovery_enabled=True), **gone)
        table.add_global_secondary_index(index_name="due", partition_key=text("gpk"), sort_key=text("gsk"))
        ddb.Table(self, "Steps", table_name=f"{NAME}-steps", partition_key=text("PK"), sort_key=text("SK"),
                  billing_mode=ddb.BillingMode.PAY_PER_REQUEST, **gone)
        big_steps = s3.Bucket(self, "BigSteps", auto_delete_objects=True, **private)
        vector_bucket = f"{NAME}-{self.account}"
        vectors = s3v.CfnVectorBucket(self, "Vectors", vector_bucket_name=vector_bucket)
        s3v.CfnIndex(self, "Help", index_name="help", vector_bucket_arn=vectors.attr_vector_bucket_arn,
                     data_type="float32", dimension=384, distance_metric="cosine",
                     metadata_configuration=s3v.CfnIndex.MetadataConfigurationProperty(
                         non_filterable_metadata_keys=["text", "title", "doc"]))

        # Uploaded help documents and their pictures. The browser reaches this bucket directly, with
        # an address that our API signs for one file and a few minutes.
        files = s3.Bucket(self, "Documents", auto_delete_objects=True, **private, lifecycle_rules=[
            s3.LifecycleRule(abort_incomplete_multipart_upload_after=Duration.days(1))])
        files.add_cors_rule(allowed_origins=["http://localhost:8100", "http://127.0.0.1:8100"], max_age=3000,
                            allowed_methods=[s3.HttpMethods.POST, s3.HttpMethods.GET])

        # ------------------------------------------------------------ queues
        queues, dead = {}, {}
        # How long a message stays hidden while somebody works on it: a little more than the
        # longest job takes. AWS suggests six times that, but then the message of a killed worker is
        # stuck for half an hour. Doing one twice is harmless here: runs have a lease, payments a key.
        for q, seconds in (("runs", 360), ("payments", 60), ("events", 60), ("documents", 360)):
            dead[q] = sqs.Queue(self, f"{q}-dead", queue_name=f"{NAME}-{q}-dead", enforce_ssl=True,
                                retention_period=Duration.days(14), **gone)
            queues[q] = sqs.Queue(self, q, queue_name=f"{NAME}-{q}", visibility_timeout=Duration.seconds(seconds),
                                  dead_letter_queue=sqs.DeadLetterQueue(queue=dead[q], max_receive_count=5),
                                  enforce_ssl=True, **gone)


        # ------------------------------------------------------------ budget
        topic = sns.Topic(self, "Alarms", topic_name=f"{NAME}-alarms", enforce_ssl=True)
        if alarm_email:                                                # AWS first asks this address to agree
            topic.add_subscription(subscriptions.EmailSubscription(alarm_email))

        # A topic with its own rules forgets the standard ones, so name everyone who may send.
        for service in ("budgets",):
            topic.add_to_resource_policy(iam.PolicyStatement(
                actions=["sns:Publish"], resources=[topic.topic_arn], principals=[iam.ServicePrincipal(f"{service}.amazonaws.com")],
                conditions={"StringEquals": {"aws:SourceAccount": self.account}}))
        budgets.CfnBudget(self, "Budget", budget=budgets.CfnBudget.BudgetDataProperty(
            budget_name=NAME, budget_type="COST", time_unit="MONTHLY",
            budget_limit=budgets.CfnBudget.SpendProperty(amount=budget_usd, unit="USD"),
            cost_types=budgets.CfnBudget.CostTypesProperty(include_credit=False)),       # count what the credits pay
            notifications_with_subscribers=[budgets.CfnBudget.NotificationWithSubscribersProperty(
                notification=budgets.CfnBudget.NotificationProperty(
                    comparison_operator="GREATER_THAN", notification_type="ACTUAL", threshold=50),
                subscribers=[budgets.CfnBudget.SubscriberProperty(subscription_type="SNS", address=topic.topic_arn)])])

        for key, value in {"VectorsBucket": vector_bucket, "FilesBucket": files.bucket_name,
                           "StepsBucket": big_steps.bucket_name,
                           "AlarmTopic": topic.topic_arn}.items():
            cdk.CfnOutput(self, key, value=value)


app = cdk.App()
SupportPlatform(app, f"{NAME}-app", budget_usd=20, alarm_email=os.getenv("PLATFORM_ALARM_EMAIL", ""),
                env=cdk.Environment(account=os.environ["CDK_DEFAULT_ACCOUNT"], region=os.environ["CDK_DEFAULT_REGION"]))
cdk.Tags.of(app).add("project", NAME)
app.synth()
