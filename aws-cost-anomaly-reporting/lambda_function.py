import os
import json
import boto3
import urllib.request
from datetime import date, timedelta, datetime, timezone

ce = boto3.client("ce", region_name="us-east-1")
s3 = boto3.client("s3")
ses = boto3.client("ses", region_name=os.environ.get("SES_REGION", "us-east-1"))

S3_BUCKET = os.environ.get("S3_BUCKET")
REPORT_PREFIX = os.environ.get("REPORT_PREFIX", "daily")
FROM_EMAIL = os.environ.get("FROM_EMAIL")
TO_EMAIL = os.environ.get("TO_EMAIL")
SLACK_WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL")

TEMPLATE_KEY = f"{REPORT_PREFIX}/report.html"


def get_dates():
    today = date.today()
    yesterday = today - timedelta(days=1)
    month_start = today.replace(day=1)
    tomorrow = today + timedelta(days=1)
    return today, yesterday, month_start, tomorrow


def get_daily_cost_by_service(start_date, end_date):
    return ce.get_cost_and_usage(
        TimePeriod={
            "Start": start_date.isoformat(),
            "End": end_date.isoformat()
        },
        Granularity="DAILY",
        Metrics=["UnblendedCost"],
        GroupBy=[
            {"Type": "DIMENSION", "Key": "SERVICE"}
        ]
    )


def get_mtd_cost(month_start, end_date):
    return ce.get_cost_and_usage(
        TimePeriod={
            "Start": month_start.isoformat(),
            "End": end_date.isoformat()
        },
        Granularity="MONTHLY",
        Metrics=["UnblendedCost"]
    )


def load_html_template():
    if not S3_BUCKET:
        raise ValueError("S3_BUCKET environment variable is missing")

    response = s3.get_object(Bucket=S3_BUCKET, Key=TEMPLATE_KEY)
    return response["Body"].read().decode("utf-8")


def build_service_rows_html(service_rows):
    filtered_rows = [row for row in service_rows if row["amount"] > 0.000001]

    if not filtered_rows:
        return """
        <tr>
            <td>No usage</td>
            <td>$0.00</td>
        </tr>
        """

    rows_html = ""
    top_service = filtered_rows[0]["service_name"]

    for row in filtered_rows:
        row_class = "highlight" if row["service_name"] == top_service else ""
        rows_html += f"""
        <tr class="{row_class}">
            <td>{row['service_name']}</td>
            <td>${row['amount']:.2f}</td>
        </tr>
        """
    return rows_html


def get_anomaly_message(service_rows):
    filtered_rows = [row for row in service_rows if row["amount"] > 0.000001]

    if not filtered_rows:
        return "No anomaly detected."

    top_service = filtered_rows[0]
    if top_service["amount"] > 5:
        return f"Potential anomaly detected in {top_service['service_name']} with spend of ${top_service['amount']:.2f}."

    return "No significant anomaly detected."


def build_recommendations(service_rows):
    recommendations = []
    service_names = [row["service_name"].lower() for row in service_rows]

    def add(msg):
        if msg not in recommendations:
            recommendations.append(msg)

    for service in service_names:
        if "ec2" in service or "elastic compute" in service:
            add("Review EC2 instance utilization, stop idle instances, and consider Savings Plans or Reserved Instances.")
        if "s3" in service or "simple storage service" in service:
            add("Optimize S3 storage classes, delete unused objects, and enable lifecycle rules for colder data.")
        if "rds" in service or "relational database" in service:
            add("Right-size RDS instances, stop non-production databases when not in use, and review backup retention.")
        if "lambda" in service:
            add("Check Lambda memory settings, reduce execution duration, and review repeated invocations.")
        if "cloudwatch" in service:
            add("Reduce CloudWatch log retention and clean up unnecessary custom metrics.")
        if "data transfer" in service:
            add("Review inter-region and internet data transfer to reduce avoidable networking costs.")
        if "nat gateway" in service:
            add("Review NAT Gateway traffic patterns and consider architecture changes to reduce egress costs.")
        if "elastic load balancing" in service or "load balancer" in service:
            add("Check whether all load balancers are required and remove underused ones.")
        if "ebs" in service or "elastic block store" in service:
            add("Delete unattached EBS volumes and snapshots that are no longer needed.")

    if not recommendations:
        recommendations.append("Current AWS spend appears limited. Continue monitoring service growth and enable budgets for early warnings.")

    recommendations_html = ""
    for item in recommendations[:6]:
        recommendations_html += f"<li>{item}</li>"

    return recommendations_html


def build_html(report_date, mtd_total, service_rows):
    template_html = load_html_template()

    filtered_rows = [row for row in service_rows if row["amount"] > 0.000001]
    rows_html = build_service_rows_html(service_rows)
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    top_service = filtered_rows[0]["service_name"] if filtered_rows else "N/A"
    anomaly_message = get_anomaly_message(service_rows)
    recommendations_html = build_recommendations(service_rows)

    chart_labels = [row["service_name"] for row in filtered_rows]
    chart_values = [round(row["amount"], 2) for row in filtered_rows]

    final_html = template_html.replace("{{REPORT_DATE}}", report_date)
    final_html = final_html.replace("{{MONTH_TO_DATE_TOTAL}}", f"{mtd_total:.2f}")
    final_html = final_html.replace("{{TOP_SERVICE}}", top_service)
    final_html = final_html.replace("{{GENERATED_AT}}", generated_at)
    final_html = final_html.replace("{{SERVICE_ROWS}}", rows_html)
    final_html = final_html.replace("{{ANOMALY_MESSAGE}}", anomaly_message)
    final_html = final_html.replace("{{CHART_LABELS}}", json.dumps(chart_labels))
    final_html = final_html.replace("{{CHART_VALUES}}", json.dumps(chart_values))
    final_html = final_html.replace("{{SERVICE_COUNT}}", str(len(filtered_rows)))
    final_html = final_html.replace("{{RECOMMENDATIONS}}", recommendations_html)

    return final_html


def upload_report_to_s3(html_content, report_key):
    if not S3_BUCKET:
        raise ValueError("S3_BUCKET environment variable is missing")

    s3.put_object(
        Bucket=S3_BUCKET,
        Key=report_key,
        Body=html_content.encode("utf-8"),
        ContentType="text/html"
    )

    print(f"Uploaded final report to s3://{S3_BUCKET}/{report_key}")


def upload_json_history_to_s3(report_data, report_key):
    if not S3_BUCKET:
        raise ValueError("S3_BUCKET environment variable is missing")

    s3.put_object(
        Bucket=S3_BUCKET,
        Key=report_key,
        Body=json.dumps(report_data, indent=2).encode("utf-8"),
        ContentType="application/json"
    )

    print(f"Uploaded JSON history to s3://{S3_BUCKET}/{report_key}")


def send_email(subject, html_body):
    if not FROM_EMAIL:
        raise ValueError("FROM_EMAIL environment variable is missing")
    if not TO_EMAIL:
        raise ValueError("TO_EMAIL environment variable is missing")

    ses.send_email(
        Source=FROM_EMAIL,
        Destination={"ToAddresses": [TO_EMAIL]},
        Message={
            "Subject": {"Data": subject},
            "Body": {
                "Html": {"Data": html_body}
            }
        }
    )

    print("Email sent successfully")


def send_slack_message(message):
    if not SLACK_WEBHOOK_URL:
        print("Slack webhook not configured, skipping Slack notification")
        return

    payload = json.dumps({"text": message}).encode("utf-8")

    req = urllib.request.Request(
        SLACK_WEBHOOK_URL,
        data=payload,
        headers={"Content-Type": "application/json"}
    )

    with urllib.request.urlopen(req) as response:
        print(f"Slack notification sent successfully: {response.status}")


def lambda_handler(event, context):
    try:
        print("=== Lambda Execution Started ===")

        today, yesterday, month_start, tomorrow = get_dates()

        daily_resp = get_daily_cost_by_service(yesterday, today)
        mtd_resp = get_mtd_cost(month_start, tomorrow)

        results_by_time = daily_resp.get("ResultsByTime", [])
        groups = results_by_time[0].get("Groups", []) if results_by_time else []

        service_rows = []
        for g in groups:
            service_name = g["Keys"][0]
            amount = float(g["Metrics"]["UnblendedCost"]["Amount"])
            if amount > 0:
                service_rows.append({
                    "service_name": service_name,
                    "amount": amount
                })

        service_rows.sort(key=lambda x: x["amount"], reverse=True)
        service_rows = service_rows[:10]

        mtd_results = mtd_resp.get("ResultsByTime", [])
        mtd_total = 0.0
        if mtd_results:
            mtd_total = float(mtd_results[0]["Total"]["UnblendedCost"]["Amount"])

        report_date = yesterday.isoformat()
        anomaly_message = get_anomaly_message(service_rows)

        html_report = build_html(report_date, mtd_total, service_rows)

        html_report_key = f"{REPORT_PREFIX}/{report_date}-report.html"
        upload_report_to_s3(html_report, html_report_key)

        history_key = f"json-history/{report_date}-report.json"
        report_data = {
            "report_date": report_date,
            "month_to_date_total": round(mtd_total, 2),
            "top_service": service_rows[0]["service_name"] if service_rows else "N/A",
            "anomaly_message": anomaly_message,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "service_rows": service_rows
        }
        upload_json_history_to_s3(report_data, history_key)

        send_email(
            subject=f"AWS Cost Monitoring System Report | {report_date}",
            html_body=html_report
        )

        slack_message = (
            f"AWS Cost Report Generated\n"
            f"Date: {report_date}\n"
            f"MTD Total: ${mtd_total:.2f}\n"
            f"Top Service: {service_rows[0]['service_name'] if service_rows else 'N/A'}\n"
            f"Anomaly: {anomaly_message}\n"
            f"S3 Report: s3://{S3_BUCKET}/{html_report_key}"
        )
        send_slack_message(slack_message)

        print("Report Date:", report_date)
        print("Total Services:", len(service_rows))
        print("S3 HTML Key:", html_report_key)
        print("S3 JSON Key:", history_key)
        print("=== Execution Completed Successfully ===")

        return {
            "message": "Report generated, uploaded to S3, emailed successfully, Slack notification sent.",
            "report_date": report_date,
            "month_to_date_total": round(mtd_total, 2),
            "s3_report_key": html_report_key,
            "s3_json_history_key": history_key,
            "service_count": len(service_rows),
            "anomaly_message": anomaly_message
        }

    except Exception as e:
        print("Lambda execution failed:", str(e))
        raise e