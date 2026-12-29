output "container_id" {
  description = "Short ID of the Terraform-managed container."
  value       = substr(docker_container.demo_app.id, 0, 12)
}

output "container_name" {
  description = "Name of the Terraform-managed container."
  value       = docker_container.demo_app.name
}

output "url" {
  description = "Local URL to reach the container."
  value       = "http://127.0.0.1:${var.host_port}"
}
