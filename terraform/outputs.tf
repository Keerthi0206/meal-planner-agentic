output "bucket" {
  description = "The S3 bucket for copies of plans"
  value       = aws_s3_bucket.copies.bucket
}

output "secret" {
  description = "The Secrets Manager secret that holds the AI key"
  value       = aws_secretsmanager_secret.gemini.name
}

output "table" {
  description = "The DynamoDB table with everyone's weekly plans"
  value       = aws_dynamodb_table.plans.name
}

output "ec2_instance" {
  description = "The practice EC2 server"
  value       = one(aws_instance.example[*].id)
}
