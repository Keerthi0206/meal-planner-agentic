# The app's AWS resources, created in LocalStack. The README says how to run this.

terraform {
  required_version = ">= 1.11"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }
}

# Talks to LocalStack only. The login is not a real one, so this can never reach a real AWS account.
provider "aws" {
  region                      = "us-east-1"
  access_key                  = "test"
  secret_key                  = "test"
  s3_use_path_style           = true
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true

  endpoints {
    dynamodb       = var.localstack_url
    ec2            = var.localstack_url
    s3             = var.localstack_url
    secretsmanager = var.localstack_url
  }
}

# Where the Copies button saves plans.
resource "aws_s3_bucket" "copies" {
  bucket        = "meal-planner-backups" # app/cloud.py uses the same name
  force_destroy = true                   # "terraform destroy" also deletes the copies in it
}

resource "aws_s3_bucket_public_access_block" "copies" {
  bucket                  = aws_s3_bucket.copies.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Everyone's weekly plans. The app writes one item for each planned meal, and one with the week's total.
resource "aws_dynamodb_table" "plans" {
  name         = "meal-planner-plans" # app/cloud.py uses the same name
  billing_mode = "PAY_PER_REQUEST"    # no fixed size to choose

  hash_key  = "user" # whose plan it is, such as user-1
  range_key = "slot" # when it is, such as 2026-12-28#1-Monday#3-dinner

  # Only the two keys are listed. DynamoDB items can have any other fields without saying so first.
  attribute {
    name = "user"
    type = "S"
  }

  attribute {
    name = "slot"
    type = "S"
  }
}

# The AI key the chat helper uses.
resource "aws_secretsmanager_secret" "gemini" {
  name                    = "meal-planner/gemini" # app/cloud.py uses the same name
  description             = "Gemini key for the chat helper"
  recovery_window_in_days = 0 # delete at once, so it can be created again
}

resource "aws_secretsmanager_secret_version" "gemini" {
  count     = nonsensitive(var.gemini_api_key != "") ? 1 : 0
  secret_id = aws_secretsmanager_secret.gemini.id

  # "wo" means write-only: Terraform sends the key but never saves it in its own files.
  secret_string_wo         = var.gemini_api_key
  secret_string_wo_version = 1
}
