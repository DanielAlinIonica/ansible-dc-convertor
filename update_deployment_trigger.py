#!/usr/bin/env python3
import subprocess
import json
import sys
from datetime import datetime
import shutil
import time

# Use 'oc' if available, fallback to 'kubectl'
OC_CMD = "oc" if shutil.which("oc") else "kubectl"

def log(message, level="INFO"):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] [{level}] {message}")

def run_cmd(args, description=""):
    try:
        log(f"Running command: {' '.join([OC_CMD] + args)}")
        if description:
            log(description)
        result = subprocess.run([OC_CMD] + args, capture_output=True, text=True, check=True)
        log("Command succeeded", level="SUCCESS")
        return result.stdout.strip()
    except subprocess.CalledProcessError as e:
        log(f"Command failed: {' '.join([OC_CMD] + args)}", level="ERROR")
        log(f"stderr: {e.stderr}", level="ERROR")
        sys.exit(1)

def get_deployments(namespace):
    log(f"Retrieving all deployments in namespace '{namespace}'...")
    output = run_cmd(["-n", namespace, "get", "deployments", "-o", "json"])
    data = json.loads(output)
    deployments = data.get("items", [])
    if not deployments:
        log(f"No deployments found in namespace '{namespace}'. Exiting.", level="WARNING")
        sys.exit(0)
    log(f"Found {len(deployments)} deployments in namespace '{namespace}'.")
    return deployments

def build_trigger_annotation(deployment_name):
    """Build the trigger annotation without any spaces."""
    log(f"Building image trigger annotation for deployment '{deployment_name}'...")
    if deployment_name.endswith("-deployment"):
        image_stream_name = deployment_name[:-len("-deployment")]
    else:
        image_stream_name = deployment_name
    image_stream_tag = f"{image_stream_name}:latest"
    annotation = [
        {
            "from": {"kind": "ImageStreamTag", "name": image_stream_tag},
            "fieldPath": f'spec.template.spec.containers[?(@.name=="{image_stream_name}")].image'
        }
    ]
    # Remove all spaces by using separators in json.dumps
    annotation_json = json.dumps(annotation, separators=(',', ':'))
    log(f"Annotation to apply (no spaces): {annotation_json}")
    return annotation_json

def patch_deployment(namespace, deployment_name, annotation):
    log(f"Patching deployment '{deployment_name}' with image trigger annotation...")
    patch = {"metadata": {"annotations": {"image.openshift.io/triggers": annotation}}}
    patch_str = json.dumps(patch, separators=(',', ':'))
    run_cmd(["-n", namespace, "patch", "deployment", deployment_name, "--type=merge", "-p", patch_str],
            description=f"Patching deployment '{deployment_name}'")
    log(f"Deployment '{deployment_name}' patched successfully.", level="SUCCESS")



def rollout_deployment(namespace, deployment_name, kind="Deployment"):
    """Force a rollout by patching pod template annotations (works in all OpenShift versions)."""
    ts = str(int(time.time()))
    log(f"Forcing rollout of {kind} '{deployment_name}' by patching pod template annotation...")
    patch = {
        "spec": {
            "template": {
                "metadata": {
                    "annotations": {
                        "force-rollout-at": ts
                    }
                }
            }
        }
    }
    patch_str = json.dumps(patch, separators=(',', ':'))
    run_cmd(["-n", namespace, "patch", kind.lower(), deployment_name, "--type=merge", "-p", patch_str],
            description=f"Forcing rollout for {kind} '{deployment_name}'")
    log(f"Rollout forced for {kind} '{deployment_name}'.", level="SUCCESS")



def main():
    if len(sys.argv) < 2:
        log("Usage: python3 script.py <namespace>", level="ERROR")
        sys.exit(1)

    namespace = sys.argv[1]
    log(f"Starting deployment trigger update process in namespace '{namespace}'...\n")

    deployments = get_deployments(namespace)
    
    for dep in deployments:
        dep_name = dep["metadata"]["name"]
        annotations = dep["metadata"].get("annotations") or {}
        if "image.openshift.io/triggers" in annotations:
            log(f"Deployment '{dep_name}' already has trigger annotation. Skipping.", level="INFO")
            continue    
        log(f"Processing deployment '{dep_name}'...")
        annotation = build_trigger_annotation(dep_name)
        patch_deployment(namespace, dep_name, annotation)
        rollout_deployment(namespace, dep_name)
        log(f"Deployment '{dep_name}' processed successfully. Great job! Worked!!!.\n", level="SUCCESS")
        break
    else:
        log("No deployments without trigger annotation were found.", level="INFO")
        
if __name__ == "__main__":
    main()
