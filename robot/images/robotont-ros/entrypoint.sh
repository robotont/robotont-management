#!/bin/bash
# Source ROS 2 and the Robotont workspace, then run the command.
set -e
# shellcheck disable=SC1090
source "/opt/ros/${ROS_DISTRO}/setup.bash"
if [ -f /home/robotont/ros2_ws/install/setup.bash ]; then
  # shellcheck disable=SC1091
  source /home/robotont/ros2_ws/install/setup.bash
fi
# The "shell" stack: the ssh password of the user robotont is the robot password.
if [ -n "${SHELL_PASSWORD:-}" ]; then
  echo "robotont:${SHELL_PASSWORD}" | chpasswd
fi
exec "$@"
