CLUSTER ?= demo-lab

.PHONY: cluster-up install-addons deploy status load cluster-down

cluster-up:
	kind create cluster --name $(CLUSTER) --config kind-config.yaml

install-addons:
	kubectl apply -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/controller-v1.12.1/deploy/static/provider/kind/deploy.yaml
	kubectl apply -f https://github.com/kubernetes-sigs/metrics-server/releases/latest/download/components.yaml
	kubectl patch deployment metrics-server -n kube-system --type=json \
		-p='[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
	kubectl wait --namespace ingress-nginx \
		--for=condition=ready pod \
		--selector=app.kubernetes.io/component=controller \
		--timeout=120s
	kubectl rollout status deployment/metrics-server -n kube-system --timeout=120s

deploy:
	docker build -t demo-app:latest ../demo-app
	kind load docker-image demo-app:latest --name $(CLUSTER)
	kubectl apply -f deployment.yaml -f service.yaml -f ingress.yaml -f hpa.yaml
	kubectl rollout status deployment/demo-app --timeout=90s

status:
	kubectl get pods,svc,ingress,hpa

load:
	wrk -t4 -c40 -d60s http://127.0.0.1:8088/fast

cluster-down:
	kind delete cluster --name $(CLUSTER)
