variable "localstack_url" {
  description = "Where LocalStack answers. This is its name inside Docker."
  type        = string
  default     = "http://localstack:4566"
}

variable "gemini_api_key" {
  description = "Filled in from GOOGLE_API_KEY in the .env file."
  type        = string
  default     = ""
  sensitive   = true
}

variable "ec2_example" {
  description = "Set to false to leave out the practice EC2 server."
  type        = bool
  default     = true
}
