"""The notice codes this product repairs; everything else is reported, not touched."""

SHAPE_DIST_CODES = frozenset(
    {
        "equal_shape_distance_diff_coordinates",
        "decreasing_or_equal_stop_time_distance",
        "decreasing_shape_distance",
        "trip_distance_exceeds_shape_distance",
    }
)

IN_SCOPE = SHAPE_DIST_CODES | frozenset(
    {
        "foreign_key_violation",
        "invalid_currency_amount",
        "stop_time_timepoint_without_times",
        "duplicate_key",
        "block_trips_with_overlapping_stop_times",
        "missing_required_field",
        "fare_transfer_rule_missing_transfer_count",
        "fare_transfer_rule_without_transfer_count",
        "missing_required_column",
        "point_near_origin",
        "invalid_line_ending",
    }
)
