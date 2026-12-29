variable "image_name" {
  description = "Local Docker image to run (built from demo-app/)."
  type        = string
  default     = "demo-app:latest"
}

variable "container_name" {
  description = "Name of the managed Docker container."
  type        = string
  default     = "demo-app-tf"
}

variable "host_port" {
  description = "Host port mapped to container port 8000."
  type        = number
  default     = 8095
}

variable "slow_delay_sec" {
  description = "Delay in seconds for the /slow endpoint."
  type        = string
  default     = "0.5"
}
