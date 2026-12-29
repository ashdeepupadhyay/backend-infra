CLUSTER ?= demo-lab

.PHONY: cluster-up install-argocd apply-app password ui status drift-test cluster-down

cluster-up:
	kind create cluster --name $(CLUSTER) --config ../k8s/kind-config.yaml
	docker build -t demo-app:latest ../demo-app
	kind load docker-image demo-app:latest --name $(CLUSTER)

install-argocd:
	kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
	kubectl apply --server-side --force-conflicts -n argocd -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml
	kubectl rollout status deployment/argocd-server -n argocd --timeout=240s
	kubectl rollout status deployment/argocd-repo-server -n argocd --timeout=240s
	kubectl rollout status statefulset/argocd-application-controller -n argocd --timeout=240s

apply-app:
	kubectl apply -f application.yaml

password:
	@kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" | base64 -d; echo

ui:
	kubectl port-forward svc/argocd-server -n argocd 8089:443

status:
	kubectl get applications -n argocd
	kubectl get pods,svc,ingress,hpa -n default

drift-test:
	kubectl delete service demo-app
	sleep 5
	kubectl get service demo-app

cluster-down:
	kind delete cluster --name $(CLUSTER)
