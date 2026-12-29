"""Everything the platform needs on AWS, as code (AWS CDK).

    uv run python scripts/aws.py deploy        # do not call CDK by hand

Read it from top to bottom: data → queues → sign-in → functions → front door → alarms.
Nothing here costs money while nobody uses it, except a few cents for storage.
"""
import os
import pathlib

import aws_cdk as cdk
from aws_cdk import Duration, RemovalPolicy
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_apigatewayv2_authorizers as authorizers
from aws_cdk import aws_apigatewayv2_integrations as integrations
from aws_cdk import aws_budgets as budgets
from aws_cdk import aws_cloudwatch as cw
from aws_cdk import aws_cloudwatch_actions as cw_actions
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_dynamodb as ddb
from aws_cdk import aws_ecr_assets as ecr_assets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lam
from aws_cdk import aws_lambda_event_sources as sources
from aws_cdk import aws_logs as logs
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_s3vectors as s3v
from aws_cdk import aws_scheduler as scheduler
from aws_cdk import aws_scheduler_targets as targets
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from aws_cdk import aws_sqs as sqs
from constructs import Construct

ROOT = pathlib.Path(__file__).resolve().parents[1]
NAME = os.getenv("PLATFORM_NAME", "support-platform")
BACKUP = "groq:openai/gpt-oss-120b"        # another company, for the day the first one is down
SECRETS = f"/{NAME}/"


class SupportPlatform(cdk.Stack):
    def __init__(self, scope: Construct, name: str, *,
                 model: str, decision_model: str, login_name: str,
                 crash_at: str, github: str,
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
        steps = ddb.Table(self, "Steps", table_name=f"{NAME}-steps", partition_key=text("PK"), sort_key=text("SK"),
                          billing_mode=ddb.BillingMode.PAY_PER_REQUEST, **gone)
        big_steps = s3.Bucket(self, "BigSteps", auto_delete_objects=True, **private)
        # The audit log: nobody can change or delete an entry for one day. Longer in production.
        audit = s3.Bucket(self, "Audit", versioned=True, object_lock_enabled=True,
                          object_lock_default_retention=s3.ObjectLockRetention.compliance(Duration.days(1)),
                          **{**private, "removal_policy": RemovalPolicy.RETAIN})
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

        # ------------------------------------------------------------ sign-in
        pool = cognito.UserPool(self, "Users", user_pool_name=NAME, self_sign_up_enabled=False,
                                sign_in_case_sensitive=False, feature_plan=cognito.FeaturePlan.ESSENTIALS,
                                password_policy=cognito.PasswordPolicy(min_length=12), custom_attributes={
                                    k: cognito.StringAttribute(mutable=True) for k in ("tenant", "user_id", "role")}, **gone)
        pool.add_domain("Login", cognito_domain=cognito.CognitoDomainOptions(domain_prefix=login_name),
                        managed_login_version=cognito.ManagedLoginVersion.NEWER_MANAGED_LOGIN)
        login_host = f"{login_name}.auth.{self.region}.amazoncognito.com"

        # ------------------------------------------------------------ functions
        image = dict(directory=str(ROOT), file="infra/Dockerfile", platform=ecr_assets.Platform.LINUX_ARM64)
        shared = {"APP_ENV": "prod", "STORE": "aws", "TABLE_NAME": NAME, "STEPS_TABLE_NAME": f"{NAME}-steps",
                  "STEPS_BUCKET": big_steps.bucket_name, "VECTORS_BUCKET": vector_bucket, "SECRETS_PATH": SECRETS,
                  "MODEL": model, "MODEL_EFFORT": "low", "MODEL_FALLBACK": BACKUP, "BACKUP_EFFORT": "medium",
                  "DECISION_MODEL": decision_model, "DECISION_SECOND": model, "DECISION_BACKUP": BACKUP,
                  "LEASE_SECONDS": "45", "TRACE": "langfuse", "FILES_BUCKET": files.bucket_name}

        def function(job: str, memory: int, seconds: int, env: dict | None = None) -> lam.DockerImageFunction:
            return lam.DockerImageFunction(
                self, f"fn-{job}", function_name=f"{NAME}-{job}", memory_size=memory, timeout=Duration.seconds(seconds),
                architecture=lam.Architecture.ARM_64, environment=env or {},
                code=lam.DockerImageCode.from_image_asset(**image, cmd=[f"support_platform.app.lambdas.{job}"]),
                log_group=logs.LogGroup(self, f"log-{job}", log_group_name=f"/aws/lambda/{NAME}-{job}",
                                        retention=logs.RetentionDays.ONE_WEEK, **gone))

        courier = function("courier", 512, 15, {"SECRETS_PATH": SECRETS})
        courier_url = courier.add_function_url(auth_type=lam.FunctionUrlAuthType.NONE)      # it checks its own key
        shared["COURIER_MCP_URL"] = f"{courier_url.url}mcp"

        api = function("api", 1024, 29, shared)
        runs = function("runs", 2048, 300, {**shared, **({"CRASH_AT": crash_at} if crash_at else {})})
        payments, events = function("payments", 768, 30, shared), function("events", 768, 30, shared)
        stream = function("stream", 512, 30, {**shared, "AUDIT_BUCKET": audit.bucket_name})
        minute = function("minute", 512, 50, shared)
        documents = function("documents", 2048, 300, shared)

        # At most 4 chats at once: a new account runs only 10 functions at the same time.
        for q, fn, most in (("runs", runs, 4), ("payments", payments, 2), ("events", events, 2),
                            ("documents", documents, 2)):
            fn.add_event_source(sources.SqsEventSource(queues[q], batch_size=1, max_concurrency=most,
                                                       report_batch_item_failures=True))
        new_row = lambda **key: lam.FilterCriteria.filter({                                 # noqa: E731
            "eventName": ["INSERT"], "dynamodb": {"Keys": {k: {"S": v} for k, v in key.items()}}})
        stream.add_event_source(sources.DynamoEventSource(
            table, starting_position=lam.StartingPosition.TRIM_HORIZON, batch_size=10, retry_attempts=5,
            bisect_batch_on_error=True, filters=[new_row(pk=["OUTBOX"]), new_row(sk=[{"prefix": "E#"}])]))
        scheduler.Schedule(self, "EveryMinute", schedule=scheduler.ScheduleExpression.rate(Duration.minutes(1)),
                           target=targets.LambdaInvoke(minute, retry_attempts=0))

        # ------------------------------------------------------------ who may do what
        for fn in (api, runs, payments, events, stream, minute, documents):
            table.grant_read_write_data(fn)
        for fn in (api, runs, payments, events):
            steps.grant_read_write_data(fn)
            big_steps.grant_read_write(fn)
            fn.add_to_role_policy(iam.PolicyStatement(
                actions=["s3vectors:QueryVectors", "s3vectors:GetVectors"],
                resources=[vectors.attr_vector_bucket_arn, f"{vectors.attr_vector_bucket_arn}/index/*"]))
        for fn in (api, documents):
            files.grant_read_write(fn)
            fn.add_to_role_policy(iam.PolicyStatement(
                actions=[f"s3vectors:{a}" for a in ("PutVectors", "GetVectors", "DeleteVectors")],
                resources=[vectors.attr_vector_bucket_arn, f"{vectors.attr_vector_bucket_arn}/index/*"]))
        secret = lambda k: self.format_arn(service="ssm", resource="parameter", resource_name=f"{NAME}{k}")   # noqa: E731
        for fn in (api, runs, payments, events, stream, minute, documents):
            fn.add_to_role_policy(iam.PolicyStatement(actions=["ssm:GetParametersByPath"], resources=[secret(""), secret("/*")]))
        courier.add_to_role_policy(iam.PolicyStatement(actions=["ssm:GetParameter"], resources=[secret("/COURIER_MCP_KEY")]))
        for q in queues.values():
            for fn in (stream, minute):
                q.grant_send_messages(fn)
                fn.add_to_role_policy(iam.PolicyStatement(actions=["sqs:GetQueueUrl"], resources=[q.queue_arn]))
        audit.grant_put(stream)
        queues["documents"].grant_send_messages(documents)            # "look again in five seconds"
        documents.add_to_role_policy(iam.PolicyStatement(actions=["sqs:GetQueueUrl"], resources=[queues["documents"].queue_arn]))

        # One role for all shops, but the keys it gives out open only one shop: the
        # shop's name is stamped on them, and the rule compares it with every row's key.
        one_shop = iam.Role(self, "OneShop", role_name=f"{NAME}-one-shop", max_session_duration=Duration.hours(1),
                            assumed_by=iam.SessionTagsPrincipal(iam.ArnPrincipal(runs.role.role_arn)))
        mine = "T#${aws:PrincipalTag/tenant}"
        rows = {"ForAllValues:StringLike": {"dynamodb:LeadingKeys": [mine, f"{mine}#*"]},
                "Null": {"dynamodb:LeadingKeys": "false"}}
        one_shop.add_to_policy(iam.PolicyStatement(resources=[table.table_arn], conditions=rows, actions=[
            f"dynamodb:{a}" for a in ("GetItem", "Query", "PutItem", "UpdateItem", "DeleteItem", "ConditionCheckItem")]))
        one_shop.add_to_policy(iam.PolicyStatement(         # and hand over an event
            resources=[table.table_arn], actions=["dynamodb:PutItem"],
            conditions={"ForAllValues:StringEquals": {"dynamodb:LeadingKeys": ["OUTBOX"]},
                        "Null": {"dynamodb:LeadingKeys": "false"}}))
        runs.add_to_role_policy(iam.PolicyStatement(actions=["sts:AssumeRole", "sts:TagSession"],
                                                    resources=[one_shop.role_arn]))
        runs.add_environment("TENANT_ROLE_ARN", one_shop.role_arn)

        # ------------------------------------------------------------ front door
        # One https address for the pages and the API. No CloudFront: AWS refuses it on a new
        # account until support has verified the account.
        web = apigw.HttpApi(self, "Web", api_name=NAME, create_default_stage=False)
        web.add_stage("Stage", stage_name="$default", auto_deploy=True,
                      throttle=apigw.ThrottleSettings(rate_limit=20, burst_limit=40))
        pages = [f"{web.api_endpoint}{path}" for path in ("/", "/approvals", "/admin", "/documents")]
        files.add_cors_rule(allowed_origins=[web.api_endpoint], allowed_methods=[s3.HttpMethods.POST, s3.HttpMethods.GET], max_age=3000)
        client = pool.add_client(
            "Page", user_pool_client_name="web-page", generate_secret=False, prevent_user_existence_errors=True,
            auth_flows=cognito.AuthFlow(admin_user_password=True),       # only with AWS keys: for the test script
            read_attributes=cognito.ClientAttributes().with_custom_attributes("tenant", "user_id", "role"),
            write_attributes=cognito.ClientAttributes().with_standard_attributes(nickname=True),
            id_token_validity=Duration.hours(1), o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(authorization_code_grant=True), scopes=[cognito.OAuthScope.OPENID],
                callback_urls=pages, logout_urls=pages))
        cognito.CfnManagedLoginBranding(self, "LoginStyle", user_pool_id=pool.user_pool_id,
                                        client_id=client.user_pool_client_id, use_cognito_provided_values=True)
        for key, value in {"COGNITO_POOL": pool.user_pool_id, "COGNITO_CLIENT": client.user_pool_client_id,
                           "COGNITO_DOMAIN": login_host}.items():
            api.add_environment(key, value)
        events.add_environment("SITE_URL", web.api_endpoint)          # the link in our emails
        # The admin page manages logins. Our code keeps each admin inside their own shop.
        pool.grant(api, *(f"cognito-idp:{a}" for a in ("ListUsers", "AdminCreateUser", "AdminUpdateUserAttributes",
                                                       "AdminEnableUser", "AdminDisableUser", "AdminUserGlobalSignOut")))

        to_api = integrations.HttpLambdaIntegration("ToApi", api)
        signed_in = authorizers.HttpUserPoolAuthorizer("SignedIn", pool, user_pool_clients=[client])
        web.add_routes(path="/v1/{proxy+}", integration=to_api, authorizer=signed_in)       # any method
        for path in ("/", "/approvals", "/admin", "/documents", "/signin.js", "/reply.js", "/logo.svg", "/font.woff2",
                     "/config.json"):                                                       # the pages themselves
            web.add_routes(path=path, integration=to_api, methods=[apigw.HttpMethod.GET])

        # ------------------------------------------------------------ alarms and budget
        topic = sns.Topic(self, "Alarms", topic_name=f"{NAME}-alarms", enforce_ssl=True)
        # AWS sends these itself, not our email code: an alarm must not need the thing it watches.
        if alarm_email:                                                # AWS first asks this address to agree
            topic.add_subscription(subscriptions.EmailSubscription(alarm_email))

        def alarm(name: str, metric: cw.IMetric, over: float, minutes: int = 1) -> None:
            cw.Alarm(self, name, alarm_name=f"{NAME}: {name}", metric=metric, threshold=over, evaluation_periods=minutes,
                     comparison_operator=cw.ComparisonOperator.GREATER_THAN_THRESHOLD,
                     treat_missing_data=cw.TreatMissingData.NOT_BREACHING).add_alarm_action(cw_actions.SnsAction(topic))
        minute1 = {"period": Duration.minutes(1)}
        parked = {f"d{i}": q.metric_approximate_number_of_messages_visible(**minute1, statistic="Maximum")
                  for i, q in enumerate(dead.values())}
        alarm("messages that keep failing", cw.MathExpression(expression="+".join(parked), using_metrics=parked, **minute1), 0)
        alarm("a worker crashed", runs.metric_errors(**minute1), 0)
        alarm("the API fails", web.metric_server_error(**minute1, statistic="Sum"), 0)
        alarm("customers wait too long", queues["runs"].metric_approximate_age_of_oldest_message(**minute1), 420)
        # The chat stays polite when the AI provider is down: every customer is handed to a person.
        # Nothing looks broken from outside, so watch for the failed calls themselves.
        refused = logs.MetricFilter(
            self, "AiFailures", log_group=runs.log_group, metric_namespace=NAME, metric_name="AiCallsFailed",
            filter_pattern=logs.FilterPattern.any_term("check intake failed", "model openai:", "model groq:"))
        alarm("the AI provider fails", refused.metric(statistic="Sum", period=Duration.minutes(5)), 2)
        alarm("out of machines", lam.Function.metric_all_throttles(**minute1), 0)
        # A topic with its own rules forgets the standard ones, so name everyone who may send.
        for service in ("cloudwatch", "budgets"):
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

        # ------------------------------------------------------------ deploying from GitHub
        # GitHub proves which repository and branch is asking. No AWS key is stored there.
        if github:
            trust = iam.CfnOIDCProvider(self, "GitHub", url="https://token.actions.githubusercontent.com",
                                        client_id_list=["sts.amazonaws.com"])
            deployer = iam.Role(self, "Deployer", role_name=f"{NAME}-deployer", assumed_by=iam.WebIdentityPrincipal(
                trust.attr_arn, {"StringEquals": {
                    "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
                    "token.actions.githubusercontent.com:sub": f"repo:{github}:ref:refs/heads/main"}}))
            deployer.add_to_policy(iam.PolicyStatement(        # CDK's own roles do the work
                actions=["sts:AssumeRole"], resources=[f"arn:aws:iam::{self.account}:role/cdk-*"]))
            cdk.CfnOutput(self, "DeployerRole", value=deployer.role_arn)

        for key, value in {"VectorsBucket": vector_bucket, "FilesBucket": files.bucket_name,
                           "Site": web.api_endpoint, "Pool": pool.user_pool_id, "Client": client.user_pool_client_id,
                           "LoginHost": login_host,
                           "AuditBucket": audit.bucket_name, "OneShopRole": one_shop.role_arn, "CourierUrl": courier_url.url,
                           "AlarmTopic": topic.topic_arn}.items():
            cdk.CfnOutput(self, key, value=value)


app = cdk.App()
SupportPlatform(app, f"{NAME}-app", budget_usd=20, alarm_email=os.getenv("PLATFORM_ALARM_EMAIL", ""),
                model=os.environ["PLATFORM_MODEL"], decision_model=os.environ["PLATFORM_DECISION_MODEL"],
                login_name=os.environ["PLATFORM_LOGIN_NAME"],
                crash_at=os.getenv("PLATFORM_CRASH_AT", ""), github=os.getenv("PLATFORM_GITHUB", ""),
                env=cdk.Environment(account=os.environ["CDK_DEFAULT_ACCOUNT"], region=os.environ["CDK_DEFAULT_REGION"]))
cdk.Tags.of(app).add("project", NAME)
app.synth()
