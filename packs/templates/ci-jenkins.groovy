// Jenkinsfile — build, test and scan on every pull request; sign, attest and deploy from main.
// Same checks as SpecLoom's gates. Agents run as containers (Kubernetes or Docker plugin); no long-lived cloud keys:
// deploy with the cloud's OIDC/workload identity (e.g. the Jenkins OIDC Provider plugin + federated credentials).
pipeline {
  agent none
  options { timestamps(); disableConcurrentBuilds(abortPrevious: true); timeout(time: 60, unit: 'MINUTES') }
  stages {
    stage('Lint + test') {
      agent { docker { image '<image with the lane toolchain>' } }
      steps { sh '<install + format check + lint + type check + test with coverage for each lane>' }
      post { always { junit allowEmptyResults: true, testResults: '**/junit*.xml' } }
    }
    stage('Security') {
      parallel {
        stage('SAST') {
          agent { docker { image 'semgrep/semgrep' } }
          steps { sh 'semgrep scan --config p/owasp-top-ten --config p/cwe-top-25 --error .' }
        }
        stage('Secrets') {
          agent { docker { image 'ghcr.io/gitleaks/gitleaks:v8.21.2'; args '--entrypoint=' } }
          steps { sh 'gitleaks detect --source . --redact' }
        }
        stage('Dependencies + IaC') {
          agent { docker { image 'aquasec/trivy:0.69.3'; args '--entrypoint=' } }   // never 0.69.4-0.69.6
          steps { sh 'trivy fs --scanners vuln,misconfig,secret --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 .' }
        }
      }
    }
    stage('Image, SBOM, signature') {
      when { branch 'main' }
      agent { label 'docker' }
      steps {
        sh '''
          docker build -t "$REGISTRY/$APP:$GIT_COMMIT" .
          docker push "$REGISTRY/$APP:$GIT_COMMIT"
          syft "$REGISTRY/$APP:$GIT_COMMIT" -o cyclonedx-json > sbom.cdx.json
          cosign sign --yes "$REGISTRY/$APP:$GIT_COMMIT"                       # keyless (OIDC) or KMS key
          cosign attest --yes --type cyclonedx --predicate sbom.cdx.json "$REGISTRY/$APP:$GIT_COMMIT"
        '''
        archiveArtifacts artifacts: 'sbom.cdx.json'
      }
    }
    stage('Deploy (canary, auto rollback)') {
      when { branch 'main' }
      agent { label 'deploy' }
      steps { sh '<helm upgrade --install --atomic --wait … / platform canary command>' }
    }
  }
}
