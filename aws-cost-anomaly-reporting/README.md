AWS Cost Monitoring System

-Overview

This project automates AWS cost monitoring using Lambda, Cost Explorer, S3, SES, and EventBridge.

-Features

* Fetch daily AWS cost data
* Generate HTML cost reports
* Store reports in S3
* Send reports via email (SES)
* Fully automated using EventBridge

-Architecture

Lambda → Cost Explorer → HTML Report → S3 → SES → Email

-Technologies Used

* AWS Lambda
* AWS Cost Explorer
* Amazon S3
* Amazon SES
* Amazon EventBridge

-How it Works

1. EventBridge triggers Lambda daily
2. Lambda fetches cost data
3. Generates HTML report
4. Uploads to S3
5. Sends email via SES

-Shiva Singh
