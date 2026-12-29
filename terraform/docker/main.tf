resource "docker_network" "tf_net" {
  name   = "demo-tf-net"
  driver = "bridge"
}

data "docker_image" "demo_app" {
  name = var.image_name
}

resource "docker_container" "demo_app" {
  name  = var.container_name
  image = data.docker_image.demo_app.id

  networks_advanced {
    name = docker_network.tf_net.name
  }

  env = [
    "SLOW_DELAY_SEC=${var.slow_delay_sec}",
  ]

  ports {
    internal = 8000
    external = var.host_port
  }

  restart = "unless-stopped"
}
