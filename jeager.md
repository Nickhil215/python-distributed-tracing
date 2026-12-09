Step-by-Step Guide to Deploy Jaeger with Helm
Install Helm
Ensure you have Helm installed. Refer to the Helm documentation for installation instructions.

Add Jaeger Helm Repository:
helm repo add jaegertracing https://jaegertracing.github.io/helm-charts
Update Helm Repositories:
helm repo update
Install Jaeger Chart:
helm search repo jaegertracing/jaeger
For more detailed instructions, visit the Jaeger Helm Charts GitHub page.

Saving and Customizing Jaeger’s values.yaml
Get values.yaml:
Download the default configuration:

helm show values jaegertracing/jaeger > jaeger.yaml
Save the File:
The above command saves the default configuration to jaeger.yaml.

Modify jaeger.yaml for All-in-One Mode:
Adjust the configuration to deploy Jaeger in all-in-one mode:

   provisionDataStore:
     cassandra: false
   allInOne:
     enabled: true
   storage:
     type: memory
   agent:
     enabled: false
   collector:
     enabled: false
   query:
     enabled: false
Deploy Jaeger
Use the customized configuration to deploy Jaeger:
   helm upgrade --install jaeger jaegertracing/jaeger \
     --namespace devops \
     --create-namespace \
     --history-max 3 \
     --values jaeger.yaml
Check Deployment Status:
helm status jaeger
Expected output:

   NAME: jaeger
   LAST DEPLOYED: <DEPLOYMENT_DATE>
   NAMESPACE: devops
   STATUS: deployed
   REVISION: 2
   TEST SUITE: None
   NOTES:
   ###################################################################
   ### IMPORTANT: Ensure that storage is explicitly configured     ###
   ### Default storage options are subject to change.              ###
   ###                                                             ###
   ### IMPORTANT: The use of <component>.env: {...} is deprecated. ###
   ### Please use <component>.extraEnv: [] instead.                ###
   ###################################################################

   You can log into the Jaeger Query UI here:

     export POD_NAME=$(kubectl get pods --namespace devops -l "app.kubernetes.io/instance=jaeger,app.kubernetes.io/component=query" -o jsonpath="{.items[0].metadata.name}")
     echo http://127.0.0.1:8080/
     kubectl port-forward --namespace devops $POD_NAME 8080:16686
Access Jaeger Query UI
Use port forwarding to access the Jaeger UI:

kubectl port-forward svc/jaeger-query -n devops 16686:16686
