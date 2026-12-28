# An example EC2 server, for practice. The app does not use it, because the app runs in Docker.
# In LocalStack it is only a record: it can be listed and stopped, but nothing runs in it.

resource "aws_security_group" "example" {
  count       = var.ec2_example ? 1 : 0
  name        = "meal-planner-example"
  description = "Lets web traffic in and everything out"

  ingress {
    description = "Meal planner port"
    from_port   = 8000
    to_port     = 8000
    protocol    = "tcp"
    cidr_blocks = ["10.0.0.0/8"] # private networks only
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
}

# Looks up the newest Amazon Linux, the system the server starts with. Ids differ from place to place, so it is not written here.
data "aws_ami" "linux" {
  count       = var.ec2_example ? 1 : 0
  most_recent = true
  owners      = ["137112412989"] # Amazon's own account for Amazon Linux

  filter {
    name   = "name"
    values = ["al2023-ami-2023*-x86_64", "al2022-ami-*-x86_64", "amzn2-ami-hvm-*-x86_64-gp2"]
  }
}

resource "aws_instance" "example" {
  count                  = var.ec2_example ? 1 : 0
  ami                    = data.aws_ami.linux[0].id
  instance_type          = "t3.micro" # a small, cheap size
  vpc_security_group_ids = [aws_security_group.example[0].id]

  tags = {
    Name = "meal-planner-example"
  }
}
