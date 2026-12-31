extends CharacterBody3D

const WAYPOINTS: Array[Vector3] = [Vector3(-4.0, 1.0, 0.0), Vector3(4.0, 1.0, 0.0)]
const PATROL_SPEED := 2.0
const CHASE_SPEED := 3.5
const DETECT_RANGE := 3.0
const STOP_DISTANCE := 0.5

var state: String = "Patrol"
var _waypoint_index: int = 1

@onready var _player: Node3D = get_parent().get_node("Player")
@onready var _label: Label = get_parent().get_node("UI/StateLabel")


func _ready() -> void:
	_set_state("Patrol")


func _set_state(value: String) -> void:
	state = value
	if _label != null:
		_label.text = value


func _physics_process(delta: float) -> void:
	var to_player: Vector3 = _player.global_position - global_position
	to_player.y = 0.0
	var distance: float = to_player.length()
	if distance <= DETECT_RANGE:
		_set_state("Chase")
		if distance > STOP_DISTANCE:
			var travel: float = minf(CHASE_SPEED * delta, distance - STOP_DISTANCE)
			global_position += to_player.normalized() * travel
		return
	_set_state("Patrol")
	_patrol(delta)


func _patrol(delta: float) -> void:
	var target: Vector3 = WAYPOINTS[_waypoint_index]
	var to_target: Vector3 = target - global_position
	to_target.y = 0.0
	var distance: float = to_target.length()
	if distance <= 0.1:
		_waypoint_index = (_waypoint_index + 1) % WAYPOINTS.size()
		return
	global_position += to_target.normalized() * minf(PATROL_SPEED * delta, distance)
