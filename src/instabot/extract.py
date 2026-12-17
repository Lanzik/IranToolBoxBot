"""Isolate blocking Instagram requests so the bot can enforce a deadline."""

import json
import sys

from instaloader import Instaloader, Post


def media_urls(post):
    nodes = post.get_sidecar_nodes() if post.typename == "GraphSidecar" else [post]
    return [
        (
            node.video_url
            if node.is_video
            else node.url
            if node is post
            else node.display_url,
            node.is_video,
        )
        for node in nodes
    ]


def main():
    with Instaloader(
        quiet=True, max_connection_attempts=1, request_timeout=15
    ) as loader:
        post = Post.from_shortcode(loader.context, sys.argv[1])
        print(json.dumps(media_urls(post)))


if __name__ == "__main__":
    main()
