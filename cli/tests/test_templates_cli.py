"""meertex templates and --starter <template id> (cli/meertex/cmd_templates.py)."""

import argparse

import pytest
from meertex import cli, cmd_templates


def test_a_template_id_goes_into_the_body():
    parser = cli.build_parser()
    args = parser.parse_args(["new", "--title", "T", "--starter", "ieee-conference"])
    assert cli.project_body(args)["starter"] == "ieee-conference"
    args = parser.parse_args(["start", "2027-ict4s", "--title", "T", "--starter", "dfg-proposal"])
    assert args.starter == "dfg-proposal"
    args = parser.parse_args(["templates", "lipics"])
    assert args.id == "lipics" and args.func is cmd_templates.cmd_templates


def test_a_template_and_a_zip_do_not_go_together(tmp_path):
    kit = tmp_path / "kit.zip"
    kit.write_bytes(b"PK")
    args = argparse.Namespace(zip=str(kit))
    with pytest.raises(cli.UsageError, match="--starter ieee-conference"):
        cli._template_zip(args, {"starter": "ieee-conference"})
    assert cli._template_zip(args, {"starter": "empty"}) == b"PK"
