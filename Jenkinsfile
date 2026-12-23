pipeline {
    agent any

    options {
        skipDefaultCheckout(true)
        disableConcurrentBuilds()
        // 멈춘 빌드가 다음 빌드를 계속 기다리게 하지 않도록 전체 실행 시간을 제한한다.
        // linux/arm/v7 이미지는 QEMU에서 PyNaCl과 cffi를 소스로 빌드하므로 넉넉하게 잡는다.
        timeout(time: 120, unit: 'MINUTES')
    }

    parameters {
        string(name: 'IMAGE_PLATFORMS', defaultValue: 'linux/amd64,linux/arm64,linux/arm/v7', description: 'Target platforms for the multi-architecture image')
    }

    environment {
        IMAGE_NAME = 'dohun0310/discord-music-bot'
        REGISTRY_URL = 'https://index.docker.io/v1/'
        REGISTRY_CREDENTIALS_ID='Docker-Hub'
        BUILDX_CONFIG = "${WORKSPACE}/.buildx"
        IMAGE_PLATFORMS = "${params.IMAGE_PLATFORMS ?: 'linux/amd64,linux/arm64,linux/arm/v7'}"
    }

    stages {
        stage('Checkout') {
            steps {
                deleteDir()

                script {
                    def scmVars = checkout scm

                    env.GIT_COMMIT = scmVars.GIT_COMMIT ?: sh(
                        script: 'git rev-parse HEAD',
                        returnStdout: true
                    ).trim()

                    def branch = (
                        env.BRANCH_NAME
                            ?: scmVars.GIT_BRANCH
                            ?: env.GIT_BRANCH
                            ?: ''
                    ).replaceFirst(/^origin\//, '')

                    env.CURRENT_BRANCH = branch
                    env.PUBLISH_IMAGE = branch == 'main' ? 'true' : 'false'

                    def sanitizedBuildTag = (
                        env.BUILD_TAG ?: "build-${env.BUILD_NUMBER}"
                    ).replaceAll(/[^A-Za-z0-9._-]/, '-')

                    env.BUILDER_NAME = "discord-music-bot-builder-${sanitizedBuildTag}"
                }
            }
        }

        stage('Test') {
            steps {
                sh '''
                    set -eu
                    git archive --format=tar HEAD | docker run --rm -i python:3.14-slim sh -ec '
                        mkdir /src
                        cd /src
                        tar -xf -
                        pip install --no-cache-dir --root-user-action=ignore -q -r requirements-dev.txt
                        python -m pytest -q
                    '
                '''
            }
        }

        stage('Prepare builder') {
            steps {
                sh '''
                    set -eu
                    mkdir -p "${BUILDX_CONFIG}"
                    docker run --privileged --rm tonistiigi/binfmt --install all
                    docker buildx create \
                        --name "${BUILDER_NAME}" \
                        --driver docker-container \
                        --bootstrap
                '''
            }
        }

        stage('Build image') {
            when {
                environment name: 'PUBLISH_IMAGE', value: 'false'
            }
            steps {
                sh '''
                    set -eu
                    docker buildx build \
                        --builder "${BUILDER_NAME}" \
                        --platform "${IMAGE_PLATFORMS}" \
                        --tag "${IMAGE_NAME}:ci" \
                        .
                '''
            }
        }

        stage('Publish image') {
            when {
                environment name: 'PUBLISH_IMAGE', value: 'true'
            }
            steps {
                script {
                    def version = new Date().format('yyyy-MM-dd')

                    docker.withRegistry(env.REGISTRY_URL, env.REGISTRY_CREDENTIALS_ID) {
                        withEnv(["IMAGE_VERSION=${version}"]) {
                            sh '''
                                set -eu
                                docker buildx build \
                                    --builder "${BUILDER_NAME}" \
                                    --platform "${IMAGE_PLATFORMS}" \
                                    --tag "${IMAGE_NAME}:${IMAGE_VERSION}" \
                                    --tag "${IMAGE_NAME}:latest" \
                                    --push \
                                    .
                            '''
                        }
                    }
                }
            }
        }
    }

    post {
        always {
            sh 'docker buildx rm "${BUILDER_NAME}" >/dev/null 2>&1 || true'
            script {
                def icon = [
                    SUCCESS: '✅',
                    FAILURE: '❌',
                    ABORTED: '⚠️',
                    UNSTABLE: '⚠️'
                ].get(currentBuild.currentResult, 'ℹ️')

                def message = """${icon} ${env.JOB_NAME} #${env.BUILD_NUMBER}: ${currentBuild.currentResult}
Commit: ${(env.GIT_COMMIT ?: 'unknown').take(7)}
Build: ${env.BUILD_URL}"""

                try {
                    withCredentials([
                        string(credentialsId: 'Telegram-Token', variable: 'TELEGRAM_TOKEN'),
                        string(credentialsId: 'Telegram-ID', variable: 'TELEGRAM_ID')
                    ]) {
                        withEnv(["TELEGRAM_MESSAGE=${message}"]) {
                            def notified = sh(
                                returnStatus: true,
                                script: '''
                                    set +x
                                    # 토큰이 든 주소는 셸 내장 printf로 curl 설정 파일 형식으로 만들어 stdin으로 넘긴다.
                                    # 명령 인자에 넣으면 실행 중에 /proc/<pid>/cmdline에서 보인다.
                                    printf 'url = "https://api.telegram.org/bot%s/sendMessage"\\n' "${TELEGRAM_TOKEN}" \
                                        | curl --silent --show-error --fail --max-time 10 --output /dev/null \
                                            --config - \
                                            --data-urlencode "chat_id=${TELEGRAM_ID}" \
                                            --data-urlencode "text=${TELEGRAM_MESSAGE}"
                                '''
                            )

                            if (notified != 0) {
                                echo 'Telegram notification failed'
                            }
                        }
                    }
                } catch (Exception error) {
                    echo "Telegram notification unavailable: ${error.class.simpleName}"
                }
            }
        }
    }
}