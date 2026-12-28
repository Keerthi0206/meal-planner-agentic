output "bucket" {
  description = "The S3 bucket for copies of plans"
  value       = aws_s3_bucket.copies.bucket
}

output "secret" {
  description = "The Secrets Manager secret that holds the AI key"
  value       = aws_secretsmanager_secret.gemini.name
}
