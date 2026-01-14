import sys
import yaml
import copy
import json
import subprocess


class IndentDumper(yaml.SafeDumper):
    def increase_indent(self, flow=False, indentless=False):
        return super().increase_indent(flow, False)


def log(message: str, level: str = "INFO"):
    print(f"[{level}] {message}")


def run_cmd(args, description=None):
    cmd = ["oc"] + args
    if description:
        log(description)
    try:
        subprocess.run(cmd, check=True)
    except subprocess.CalledProcessError as e:
        log(f"Command failed: {' '.join(cmd)}", level="ERROR")
        sys.exit(1)


def build_trigger_annotation(deployment_name):
    """Build the image trigger annotation without spaces."""
    log(f"Building image trigger annotation for deployment '{deployment_name}'...")
    if deployment_name.endswith("-deployment"):
        image_stream_name = deployment_name[:-len("-deployment")]
    else:
        image_stream_name = deployment_name

    image_stream_tag = f"{image_stream_name}:stable"
    annotation = [
        {
            "from": {"kind": "ImageStreamTag", "name": image_stream_tag},
            "fieldPath": f'spec.template.spec.containers[?(@.name=="{image_stream_name}")].image'
        }
    ]
    annotation_json = json.dumps(annotation, separators=(",", ":"))
    log(f"Annotation to apply (no spaces): {annotation_json}")
    return annotation_json


def patch_deployment(namespace, deployment_name, annotation):
    log(f"Patching deployment '{deployment_name}' with image trigger annotation...")
    patch = {"metadata": {"annotations": {"image.openshift.io/triggers": annotation}}}
    patch_str = json.dumps(patch, separators=(",", ":"))
    run_cmd(["-n", namespace, "patch", "deployment", deployment_name, "--type=merge", "-p", patch_str],
            description=f"Patching deployment '{deployment_name}'")
    log(f"Deployment '{deployment_name}' patched successfully.", level="SUCCESS")


def convert_dc_to_deployment(dc: dict) -> dict:
    if dc.get("kind") != "DeploymentConfig":
        raise ValueError("Input must be a DeploymentConfig")

    metadata = dc.get("metadata", {})
    dc_spec = dc.get("spec", {})
    template = dc_spec.get("template", {})
    template_metadata = template.get("metadata", {})
    template_spec = template.get("spec", {})

    new_name = f"{metadata['name']}-deployment"

    # Duplicate labels (deepcopy avoids YAML anchors)
    labels = template_metadata.get("labels", {})
    labels_for_selector = copy.deepcopy(labels)
    labels_for_template = copy.deepcopy(labels)

    deployment = {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {
            "name": new_name,
            "namespace": metadata.get("namespace"),
            "labels": metadata.get("labels", {}),
        },
        "spec": {
            "replicas": 0,
            "selector": {
                "matchLabels": labels_for_selector
            },
            "strategy": {
                "type": "RollingUpdate",
                "rollingUpdate": {
                    "maxSurge": "25%",
                    "maxUnavailable": "25%",
                },
            },
            "template": {
                "metadata": {
                    "labels": labels_for_template,
                },
                "spec": template_spec,
            },
        },
    }

    # Handle triggers (add annotation if DeploymentConfig had imageChange triggers)
    triggers = dc_spec.get("triggers", [])
    if any(t.get("imageChangeParams") for t in triggers):
        annotation = build_trigger_annotation(new_name)
        deployment["metadata"].setdefault("annotations", {})["image.openshift.io/triggers"] = annotation

    return deployment


def main(input_file: str, output_file: str):
    with open(input_file, 'r') as f:
        dc = yaml.safe_load(f)

    deployment = convert_dc_to_deployment(dc)

    with open(output_file, 'w') as f:
        yaml.dump(
            deployment,
            f,
            Dumper=IndentDumper,
            sort_keys=False,
            default_flow_style=False,
            allow_unicode=True,
            indent=2,
            width=4096  # Prevent line wrapping
        )

    print(f"✅ Deployment written to {output_file}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python3 convert_dc_to_deployment.py <input.yaml> <output.yaml>")
        sys.exit(1)

    main(sys.argv[1], sys.argv[2])
